"""Upload validation and text extraction for PDF, DOCX, XLSX and TXT."""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ALLOWED_EXTENSIONS = {"pdf", "docx", "xlsx", "txt"}
MIME_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "txt": "text/plain",
}
MAX_ZIP_UNCOMPRESSED = 300 * 1024 * 1024
MAX_ZIP_ENTRIES = 5000
MAX_PDF_PAGES = 2000
MAX_SHEET_ROWS = 20_000
MAX_TOTAL_CHARS = 5_000_000


class ExtractionError(Exception):
    pass


@dataclass
class Segment:
    text: str
    page: int | None = None
    section: str | None = None


@dataclass
class Extracted:
    segments: list[Segment]
    page_count: int | None = None
    info: dict[str, Any] = field(default_factory=dict)

    @property
    def full_text(self) -> str:
        return "\n\n".join(s.text for s in self.segments)


def safe_filename(name: str) -> str:
    """Keep the display name harmless: no paths, no control characters."""
    name = Path(name.replace("\\", "/")).name
    name = re.sub(r"[\x00-\x1f<>:\"|?*]", "_", name).strip(" .")
    return name[:200] or "document"


def extension_of(filename: str) -> str:
    return Path(filename).suffix.lower().lstrip(".")


def sniff_ok(ext: str, head: bytes) -> bool:
    """The first bytes must match the claimed type."""
    if ext == "pdf":
        return head.lstrip()[:5] == b"%PDF-"
    if ext in ("docx", "xlsx"):
        return head[:4] == b"PK\x03\x04"
    if ext == "txt":
        return b"\x00" not in head
    return False


def _check_zip(path: Path, required_member: str) -> None:
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ExtractionError("The file has too many internal parts.")
            if sum(i.file_size for i in infos) > MAX_ZIP_UNCOMPRESSED:
                raise ExtractionError("The file expands to more than the allowed size.")
            if not any(i.filename.startswith(required_member) for i in infos):
                raise ExtractionError("The file content does not match its extension.")
    except zipfile.BadZipFile as exc:
        raise ExtractionError("The file is not a valid Office document.") from exc


def _clean(text: str) -> str:
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_pdf(path: Path) -> Extracted:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                if not reader.decrypt(""):
                    raise ExtractionError("The PDF is password protected.")
            except ExtractionError:
                raise
            except Exception as exc:
                raise ExtractionError("The PDF is encrypted and cannot be read.") from exc
        pages = len(reader.pages)
        if pages > MAX_PDF_PAGES:
            raise ExtractionError(f"The PDF has {pages} pages; the limit is {MAX_PDF_PAGES}.")
        segments = []
        for i, page in enumerate(reader.pages, start=1):
            text = _clean(page.extract_text() or "")
            if text:
                segments.append(Segment(text=text, page=i))
        info: dict[str, Any] = {}
        meta = reader.metadata
        if meta:
            for key, attr in (("title", "title"), ("author", "author"), ("creator", "creator")):
                value = getattr(meta, attr, None)
                if value:
                    info[key] = str(value)[:300]
            try:
                if meta.creation_date:
                    info["created"] = meta.creation_date.isoformat()
            except Exception:
                pass
    except PdfReadError as exc:
        raise ExtractionError("The PDF is damaged or not a real PDF.") from exc
    if not segments:
        raise ExtractionError(
            "No text could be extracted. Scanned PDFs need OCR, which is not available."
        )
    return Extracted(segments=segments, page_count=pages, info=info)


def _extract_docx(path: Path) -> Extracted:
    import docx

    _check_zip(path, "word/")
    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise ExtractionError("The DOCX file could not be opened.") from exc
    blocks: list[str] = []
    for p in document.paragraphs:
        if p.text.strip():
            prefix = "# " if p.style is not None and p.style.name.lower().startswith("heading") else ""
            blocks.append(prefix + p.text.strip())
    for t_index, table in enumerate(document.tables, start=1):
        rows = []
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            blocks.append(f"[Table {t_index}]\n" + "\n".join(rows))
    text = _clean("\n\n".join(blocks))
    if not text:
        raise ExtractionError("The DOCX file contains no text.")
    info: dict[str, Any] = {}
    props = document.core_properties
    if props.title:
        info["title"] = props.title[:300]
    if props.author:
        info["author"] = props.author[:300]
    if props.created:
        info["created"] = props.created.isoformat()
    return Extracted(segments=[Segment(text=text)], info=info)


def _extract_xlsx(path: Path) -> Extracted:
    import openpyxl

    _check_zip(path, "xl/")
    try:
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    except Exception as exc:
        raise ExtractionError("The XLSX file could not be opened.") from exc
    segments: list[Segment] = []
    sheets = []
    try:
        for ws in wb.worksheets:
            lines = []
            for r_index, row in enumerate(ws.iter_rows(values_only=True), start=1):
                if r_index > MAX_SHEET_ROWS:
                    lines.append(f"[rows after {MAX_SHEET_ROWS} omitted]")
                    break
                cells = ["" if v is None else str(v).strip() for v in row]
                while cells and not cells[-1]:
                    cells.pop()
                if any(cells):
                    lines.append(" | ".join(cells))
            sheets.append(ws.title)
            text = _clean("\n".join(lines))
            if text:
                segments.append(Segment(text=text, section=ws.title[:120]))
    finally:
        wb.close()
    if not segments:
        raise ExtractionError("The workbook contains no data.")
    return Extracted(segments=segments, info={"sheets": sheets})


def _extract_txt(path: Path) -> Extracted:
    raw = path.read_bytes()
    # UTF-16 only with its byte-order mark: without one, almost any even-length byte string "decodes" as
    # UTF-16, which silently turned Windows-Arabic (cp1256) files into unreadable text.
    candidates = ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1256", "latin-1")
    for encoding in candidates:
        try:
            text = raw.decode(encoding)
            break
        except UnicodeError:
            continue
    else:  # pragma: no cover - latin-1 never fails
        raise ExtractionError("The text file encoding is not supported.")
    text = _clean(text)
    if not text:
        raise ExtractionError("The text file is empty.")
    return Extracted(segments=[Segment(text=text)], info={"encoding": encoding})


def extract(path: Path, ext: str) -> Extracted:
    if ext == "pdf":
        result = _extract_pdf(path)
    elif ext == "docx":
        result = _extract_docx(path)
    elif ext == "xlsx":
        result = _extract_xlsx(path)
    elif ext == "txt":
        result = _extract_txt(path)
    else:
        raise ExtractionError(f"Unsupported file type '.{ext}'.")
    total = sum(len(s.text) for s in result.segments)
    if total > MAX_TOTAL_CHARS:
        raise ExtractionError("The document has more text than the system accepts.")
    return result
