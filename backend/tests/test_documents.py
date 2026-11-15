from __future__ import annotations

import hashlib
import io
import json
import math
import re
import time
import zipfile

import pytest

from app.documents import embeddings
from app.documents.analyze import basic_metadata, chunk_segments, classify_by_rules
from app.documents.extract import ExtractionError, Segment, extract, safe_filename, sniff_ok

from .conftest import call, say, start_request, wait_for_workflow

CONTRACT = """SUPPLY AGREEMENT

This Agreement is made on 2026-03-01 between Najd Aviation Services (the "Customer") and
Orion Components Ltd (the "Supplier"). The parties hereby agree as follows.

1. Term. This Agreement runs for twenty-four months from the effective date.

2. Payment. The Customer shall pay each invoice within 45 days of receipt. Late amounts
accrue interest at 1.5% per month. The total contract value is SAR 1,250,000.00.

3. Termination. Either party may terminate this Agreement with ninety days written notice.
A material breach that is not cured within thirty days allows immediate termination.

4. Governing law. This Agreement is governed by the laws of the Kingdom of Saudi Arabia.

5. Confidentiality. Each party shall keep the other party's information confidential.
"""

POLICY = """ANNUAL LEAVE POLICY

Every employee is entitled to 21 working days of paid annual leave per year. After five
years of service the entitlement rises to 30 days. Leave requests are submitted to the
line manager at least two weeks in advance. During the probation period of ninety days
no annual leave may be taken. Working hours are 8 hours per day, Sunday to Thursday.
"""


class HashEmbedder(embeddings.Embedder):
    """Test double: deterministic bag-of-words vectors, so ranking is predictable offline."""

    model_id = "test:hash-64"

    async def embed(self, texts):
        out = []
        for t in texts:
            v = [0.0] * 64
            for word in re.findall(r"\w+", t.lower()):
                v[int(hashlib.md5(word.encode()).hexdigest(), 16) % 64] += 1.0
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
        return out


@pytest.fixture(autouse=True)
def hash_embedder(request):
    if "real_model" in request.keywords:
        yield
        return
    embeddings.set_embedder(HashEmbedder())
    yield
    embeddings.set_embedder(None)


def make_pdf(pages: list[str]) -> bytes:
    """Hand-built minimal PDF (one text line per page) so tests need no PDF writer."""
    objects: list[bytes] = []
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, text in enumerate(pages):
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode()
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 3 0 R >> >> >>".encode()
        )
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{n} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def make_docx() -> bytes:
    import docx

    d = docx.Document()
    d.add_heading("Purchase Order PO-7781", level=1)
    d.add_paragraph("Ship to: Hangar 2, Riyadh. Delivery date 2026-12-05.")
    table = d.add_table(rows=2, cols=3)
    for i, cell in enumerate(("Part number", "Qty", "Unit price")):
        table.rows[0].cells[i].text = cell
    for i, cell in enumerate(("PN-4471", "12", "SAR 3,400.00")):
        table.rows[1].cells[i].text = cell
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def make_xlsx() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Budget"
    ws.append(["Department", "Budget", "Spent"])
    ws.append(["Engineering", 500000, 420000])
    ws.append(["Operations", 300000, 310000])
    wb.create_sheet("Notes").append(["Fiscal year 2026 revenue forecast"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def upload(client, name: str, data: bytes):
    return client.post("/api/documents", files={"file": (name, data, "application/octet-stream")})


def wait_ready(client, doc_id: str, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        d = client.get(f"/api/documents/{doc_id}").json()
        if d["status"] in ("ready", "failed"):
            return d
        time.sleep(0.05)
    raise AssertionError("document was not processed in time")


# --------------------------------------------------------------------------- pure functions
def test_extract_each_format(tmp_path):
    (tmp_path / "a.txt").write_bytes("مرحبا بالعالم\nHello world".encode("utf-8"))
    assert "Hello world" in extract(tmp_path / "a.txt", "txt").full_text
    (tmp_path / "a.pdf").write_bytes(make_pdf(["Invoice INV-9 amount due SAR 500.00", "Second page payment terms"]))
    pdf = extract(tmp_path / "a.pdf", "pdf")
    assert pdf.page_count == 2 and [s.page for s in pdf.segments] == [1, 2]
    assert "amount due" in pdf.segments[0].text and "Second page" in pdf.segments[1].text
    (tmp_path / "a.docx").write_bytes(make_docx())
    docx_text = extract(tmp_path / "a.docx", "docx").full_text
    assert "# Purchase Order PO-7781" in docx_text and "PN-4471 | 12 | SAR 3,400.00" in docx_text
    (tmp_path / "a.xlsx").write_bytes(make_xlsx())
    xlsx = extract(tmp_path / "a.xlsx", "xlsx")
    assert [s.section for s in xlsx.segments] == ["Budget", "Notes"]
    assert "Engineering | 500000 | 420000" in xlsx.segments[0].text


def test_extract_rejects_bad_files(tmp_path):
    (tmp_path / "empty.pdf").write_bytes(make_pdf([""]))
    with pytest.raises(ExtractionError, match="No text"):
        extract(tmp_path / "empty.pdf", "pdf")
    (tmp_path / "junk.pdf").write_bytes(b"%PDF-1.4\nthis is not really a pdf")
    with pytest.raises(ExtractionError):
        extract(tmp_path / "junk.pdf", "pdf")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("readme.txt", "not a word file")
    (tmp_path / "fake.docx").write_bytes(buf.getvalue())
    with pytest.raises(ExtractionError, match="does not match"):
        extract(tmp_path / "fake.docx", "docx")
    with pytest.raises(ExtractionError, match="Unsupported"):
        extract(tmp_path / "a.txt", "exe")


def test_sniffing_and_filenames():
    assert sniff_ok("pdf", b"%PDF-1.7 ...") and not sniff_ok("pdf", b"MZ\x90\x00")
    assert sniff_ok("docx", b"PK\x03\x04....") and not sniff_ok("xlsx", b"%PDF-")
    assert sniff_ok("txt", b"plain text") and not sniff_ok("txt", b"\x00\x01binary")
    assert safe_filename("..\\..\\windows\\system32\\evil.pdf") == "evil.pdf"
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename('a<b>:"c|d?.txt') == "a_b___c_d_.txt"


def test_rule_classifier_and_metadata():
    assert classify_by_rules(CONTRACT)[0] == "contract"
    assert classify_by_rules(POLICY)[0] == "hr_policy"
    assert classify_by_rules("Invoice INV-22. Bill to: ACME. Subtotal 100. VAT 15. Amount due SAR 115.00")[0] == "invoice"
    assert classify_by_rules("lorem ipsum dolor sit amet") == ("other", 0.2)
    assert classify_by_rules("عقد توريد بين الطرف الأول والطرف الثاني")[0] == "contract"
    meta = basic_metadata(CONTRACT, {})
    assert meta["title"] == "SUPPLY AGREEMENT" and meta["language"] == "en"
    assert "2026-03-01" in meta["dates_found"] and "SAR 1,250,000.00" in meta["amounts_found"]
    assert basic_metadata("هذا نص عربي كامل بدون حروف لاتينية", {})["language"] == "ar"


def test_chunking_keeps_pages_offsets_and_overlap():
    para = "Sentence number {} is here to fill the page with words. "
    seg1 = Segment("".join(para.format(i) for i in range(40)), page=1)
    seg2 = Segment("Final page text.", page=2)
    chunks = chunk_segments([seg1, seg2], size=400, overlap=80)
    assert len(chunks) > 5 and [c.index for c in chunks] == list(range(len(chunks)))
    assert all(len(c.text) <= 400 for c in chunks)
    assert chunks[-1].page == 2 and all(c.page == 1 for c in chunks[:-1])
    full = seg1.text + "\n\n" + seg2.text
    for c in chunks:
        assert full[c.char_start:c.char_end].strip() == c.text
    assert chunks[1].char_start < chunks[0].char_end  # overlap
    assert chunk_segments([Segment("short")], 400, 80)[0].text == "short"


# --------------------------------------------------------------------------- upload validation
def test_upload_validation(client):
    assert upload(client, "malware.exe", b"MZ....").status_code == 415
    assert upload(client, "fake.pdf", b"MZ this is an executable renamed").status_code == 415
    assert upload(client, "empty.txt", b"").status_code == 422
    from app.config import get_settings

    s = get_settings()
    old = s.max_upload_mb
    s.max_upload_mb = 1
    try:
        assert upload(client, "big.txt", b"a" * (1024 * 1024 + 10)).status_code == 413
    finally:
        s.max_upload_mb = old
    assert list(s.upload_dir.glob("*")) == []  # rejected uploads leave nothing on disk


# --------------------------------------------------------------------------- pipeline + search
def test_pipeline_classifies_chunks_embeds_and_searches(client):
    contract = upload(client, "..\\..\\supply-agreement.txt", CONTRACT.encode())
    assert contract.status_code == 201 and contract.json()["filename"] == "supply-agreement.txt"
    policy = upload(client, "leave-policy.txt", POLICY.encode())
    pdf = upload(client, "invoice.pdf", make_pdf(["Invoice INV-9 bill to ACME amount due SAR 500.00 VAT invoice",
                                                  "Payment terms thirty days subtotal invoice"]))
    docs = {name: wait_ready(client, r.json()["id"]) for name, r in
            (("contract", contract), ("policy", policy), ("pdf", pdf))}
    for d in docs.values():
        assert d["status"] == "ready", d["error"]
        assert d["classification_method"] == "rules"
        assert "No AI provider configured" in d["meta"]["classification_note"]
        assert d["chunk_count"] == len(d["chunks"]) > 0 and d["embedding_model"] == "test:hash-64"
    assert docs["contract"]["doc_type"] == "contract" and docs["policy"]["doc_type"] == "hr_policy"
    assert docs["pdf"]["doc_type"] == "invoice" and docs["pdf"]["page_count"] == 2
    assert [c["page"] for c in docs["pdf"]["chunks"]] == [1, 2]

    assert upload(client, "copy.txt", CONTRACT.encode()).status_code == 409  # same content

    hits = client.post("/api/documents/search", json={"query": "terminate agreement written notice breach"}).json()["results"]
    assert hits[0]["document_name"] == "supply-agreement.txt"
    assert "terminate" in hits[0]["text"].lower()
    assert {"chunk_id", "document_id", "chunk_index", "page", "score"} <= set(hits[0])
    hits = client.post("/api/documents/search", json={"query": "annual leave days employee entitled"}).json()["results"]
    assert hits[0]["document_name"] == "leave-policy.txt"
    only = client.post("/api/documents/search", json={"query": "invoice amount due", "doc_type": "invoice"}).json()["results"]
    assert only and all(h["doc_type"] == "invoice" for h in only) and only[0]["page"] in (1, 2)

    listing = client.get("/api/documents").json()
    assert listing["by_type"] == {"contract": 1, "hr_policy": 1, "invoice": 1}
    assert "stored_name" not in json.dumps(listing) and "sha256" not in json.dumps(listing)


def test_failed_processing_is_visible_and_can_be_deleted(client):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("readme.txt", "not a workbook")
    r = upload(client, "broken.xlsx", buf.getvalue())
    d = wait_ready(client, r.json()["id"])
    assert d["status"] == "failed" and "does not match" in d["error"] and d["chunk_count"] == 0
    assert client.delete(f"/api/documents/{d['id']}").status_code == 200
    assert client.get(f"/api/documents/{d['id']}").status_code == 404


def test_llm_classification_is_used_and_labelled_when_a_provider_exists(client, scripted):
    def handler(chat):
        assert "submit_analysis" in chat.tool_names and "<document>" in chat.user_texts[0]
        return call("submit_analysis", {
            "doc_type": "legal_notice", "confidence": 0.93, "title": "Notice of breach",
            "summary": "The supplier is notified of a breach.", "parties": ["Najd Aviation Services"],
            "key_dates": ["cure deadline: 2026-12-01"], "key_amounts": [],
        })

    scripted(handler)
    r = upload(client, "notice.txt", b"NOTICE. Without prejudice. You are in breach of the agreement. Cure by 2026-12-01.")
    d = wait_ready(client, r.json()["id"])
    assert d["status"] == "ready" and d["doc_type"] == "legal_notice" and d["classification_method"] == "llm"
    assert d["classification_confidence"] == 0.93 and d["meta"]["summary"].startswith("The supplier")
    assert d["meta"]["llm_usage"]["input_tokens"] > 0


def test_documents_agent_citations_are_verified(client, scripted):
    log = {}

    def documents(chat):
        if not chat.tool_results:
            return call("search_documents", {"query": "terminate agreement written notice", "top_k": 3})
        passages = json.loads(chat.tool_results[0][0].content)["passages"]
        real = passages[0]
        log["real"] = real
        return call("submit_report", {
            "summary": "Either party may terminate with ninety days notice.",
            "confidence": "high",
            "documents_reviewed": [real["document_name"]],
            "findings": [
                {"statement": "Termination needs ninety days written notice.", "basis": "verified_document",
                 "sources": [{"document_id": real["document_id"], "chunk_id": real["chunk_id"]}]},
                {"statement": "The penalty for early exit is SAR 2 million.", "basis": "verified_document",
                 "sources": [{"document_id": real["document_id"], "chunk_id": "00000000-0000-0000-0000-000000000000"}]},
                {"statement": "Notice periods of this length are common.", "basis": "assumption"},
                {"statement": "Notice must be written.", "basis": "verified_document",  # right passage, wrong document id
                 "sources": [{"document_id": "not-the-real-id", "chunk_id": real["chunk_id"]}]},
            ],
        })

    def handler(chat):
        if "submit_plan" in chat.tool_names:
            return call("submit_plan", {"reasoning": "docs", "direct_response": None, "subtasks": [
                {"key": "d1", "agent": "documents", "title": "Termination terms", "instructions": "Find them.", "depends_on": []}]})
        if "submit_report" in chat.tool_names:
            return documents(chat)
        return say("Final with sources.")

    scripted(handler)
    wf = wait_for_workflow(client, start_request(client, "What are the termination terms?"))
    task = wf["tasks"][0]
    assert task["status"] == "completed", task["error"]
    f = task["result"]["findings"]
    assert f[0]["basis"] == "verified_document"
    assert f[0]["sources"][0]["document_name"] == "supply-agreement.txt"  # enriched from what was retrieved
    assert f[1]["basis"] == "assumption" and f[1]["sources"] == []        # fabricated citation downgraded
    assert f[2]["basis"] == "assumption"
    assert f[3]["basis"] == "verified_document" and f[3]["sources"][0]["document_id"] == log["real"]["document_id"]
    v = task["validation"]
    assert v["downgraded"] == 1 and v["counts"] == {"verified_document": 2, "system_data": 0, "assumption": 2}
    assert v["passages_retrieved"] >= 1 and "SAR 2 million" in v["notes"][0]
    assert "00000000-0000-0000-0000-000000000000" in v["notes"][0]  # the note shows what was cited


def test_delete_removes_chunks_and_file(client):
    from app.config import get_settings

    docs = client.get("/api/documents").json()["documents"]
    target = next(d for d in docs if d["filename"] == "leave-policy.txt")
    files_before = len(list(get_settings().upload_dir.glob("*")))
    assert client.delete(f"/api/documents/{target['id']}").status_code == 200
    assert len(list(get_settings().upload_dir.glob("*"))) == files_before - 1
    hits = client.post("/api/documents/search", json={"query": "annual leave days employee entitled"}).json()["results"]
    assert all(h["document_name"] != "leave-policy.txt" for h in hits)


# --------------------------------------------------------------------------- the real model
@pytest.mark.real_model
def test_real_local_embedding_model_is_multilingual():
    """Runs the actual ONNX model (downloads it on first use)."""
    import asyncio

    embeddings.set_embedder(None)
    embedder = embeddings.get_embedder()
    assert embedder.model_id.startswith("local:")
    texts = [
        "The customer must pay each invoice within 45 days.",
        "يجب على العميل سداد كل فاتورة خلال 45 يوما.",
        "Employees get 21 days of annual leave.",
    ]
    v = asyncio.run(embedder.embed(texts))
    assert len(v) == 3 and len(v[0]) == 384
    assert abs(sum(x * x for x in v[0]) - 1.0) < 1e-3
    cos = lambda a, b: sum(x * y for x, y in zip(a, b))
    assert cos(v[0], v[1]) > cos(v[0], v[2])  # same meaning across languages beats a different topic
    assert cos(v[0], v[1]) > 0.6
    embeddings.close_embedder()


@pytest.mark.real_model
def test_local_model_runs_out_of_process_and_stops_when_idle():
    """The ~1 GB model must never load into the backend process, and must free its
    memory after the idle period."""
    import asyncio
    import os
    import sys

    from app.documents.embed_worker import worker_pid

    async def scenario():
        embedder = embeddings.LocalEmbedder(
            "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", idle_s=1
        )
        assert not embedder.running
        vec = (await embedder.embed(["hello"]))[0]
        assert len(vec) == 384 and embedder.running
        loop = asyncio.get_running_loop()
        child = await loop.run_in_executor(embedder._get_executor(), worker_pid)
        assert child != os.getpid()
        await asyncio.sleep(1.6)
        assert not embedder.running  # stopped after 1 s idle
        await embedder.embed(["restarts on demand"])
        assert embedder.running
        embedder.close()
        assert not embedder.running

    asyncio.run(scenario())
    assert "fastembed" not in sys.modules and "onnxruntime" not in sys.modules


def test_text_encodings_arabic_windows_utf8_and_utf16(tmp_path):
    """Windows-Arabic (cp1256) text must not be mistaken for UTF-16, which produced unreadable text."""
    arabic = "3. البدلات اليومية"
    raw = arabic.encode("cp1256")
    raw.decode("utf-16")  # proof: these bytes "decode" as UTF-16, which is what the old order did
    cases = {
        "cp1256.txt": (raw, "cp1256"),
        "utf8.txt": (arabic.encode("utf-8"), "utf-8-sig"),
        "utf8bom.txt": (b"\xef\xbb\xbf" + arabic.encode("utf-8"), "utf-8-sig"),
        "utf16.txt": (arabic.encode("utf-16"), "utf-16"),  # Python writes the BOM
    }
    for name, (data, encoding) in cases.items():
        path = tmp_path / name
        path.write_bytes(data)
        result = extract(path, "txt")
        assert result.info["encoding"] == encoding, name
        assert result.full_text == arabic, name
