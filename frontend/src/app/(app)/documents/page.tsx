"use client";

import { FileSearch, FileText, RefreshCw, Search, Trash2, Upload } from "lucide-react";
import { useRef, useState, type DragEvent, type FormEvent } from "react";
import { ClassifiedBy } from "@/components/business";
import { Donut, PALETTE } from "@/components/lazy";
import { Badge, Button, Card, CardHeader, Drawer, Empty, ErrorBox, KV, Loading, Modal, Notice, PageHeader, StatusPill, cx, useToast } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { denied, useUser } from "@/lib/auth";
import { bytes, dateTime, titleCase } from "@/lib/format";
import { useLiveRefresh } from "@/lib/live";
import type { DocumentRow, SearchHit } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { useT } from "@/lib/i18n";

interface Listing {
  documents: DocumentRow[];
  by_type: Record<string, number>;
  doc_types: string[];
  embedding_model: string;
  limits: { max_upload_mb: number; extensions: string[] };
  embedding_idle_s: number | null;
}

export default function DocumentsPage() {
  const { t } = useT();
  const user = useUser();
  const toast = useToast();
  const [type, setType] = useState("");
  const list = useApi<Listing>(`/api/documents${type ? `?doc_type=${type}` : ""}`);
  const [uploading, setUploading] = useState<string[]>([]);
  const [uploadErrors, setUploadErrors] = useState<string[]>([]);
  const [dragging, setDragging] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<DocumentRow | null>(null);
  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const blocked = denied(user, "operator");

  useLiveRefresh(list.reload, ["document.status"], 300);

  async function uploadFiles(files: FileList | File[]) {
    const arr = Array.from(files);
    if (!arr.length) return;
    setUploadErrors([]);
    setUploading(arr.map((f) => f.name));
    const errors: string[] = [];
    for (const file of arr) {
      try {
        await api.upload<DocumentRow>("/api/documents", file);
      } catch (e) {
        errors.push(`${file.name}: ${errorMessage(e)}`);
      }
      setUploading((u) => u.filter((n) => n !== file.name));
    }
    setUploadErrors(errors);
    if (errors.length < arr.length) toast("ok", t(`${arr.length - errors.length} file(s) uploaded. Processing started.`));
    list.reload();
    if (fileInput.current) fileInput.current.value = "";
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    if (!blocked) void uploadFiles(e.dataTransfer.files);
  }

  async function search(e: FormEvent) {
    e.preventDefault();
    if (query.trim().length < 2) return;
    setSearching(true);
    setSearchError(null);
    try {
      const r = await api.post<{ results: SearchHit[] }>("/api/documents/search", { query: query.trim(), top_k: 8, doc_type: type || null });
      setHits(r.results);
    } catch (err) {
      setSearchError(errorMessage(err));
    } finally {
      setSearching(false);
    }
  }

  async function reprocess(doc: DocumentRow) {
    try {
      await api.post(`/api/documents/${doc.id}/reprocess`);
      toast("info", t("Reprocessing started."));
      list.reload();
    } catch (e) {
      toast("bad", errorMessage(e));
    }
  }

  async function remove() {
    if (!deleting) return;
    try {
      await api.del(`/api/documents/${deleting.id}`);
      toast("ok", t("Document deleted."));
      setHits(null);
      setDeleting(null);
      list.reload();
    } catch (e) {
      toast("bad", errorMessage(e));
    }
  }

  const d = list.data;
  const typeData = Object.entries(d?.by_type ?? {}).map(([name, value], i) => ({ name: titleCase(name), value, color: PALETTE[i % PALETTE.length] }));

  return (
    <>
      <PageHeader
        title={t("Document Center")}
        description={t("Upload company documents. Each one is extracted, classified, split into passages and embedded so agents can search it and cite the exact source.")}
        actions={
          <>
            <input ref={fileInput} type="file" multiple hidden accept={d?.limits.extensions.map((x) => `.${x}`).join(",")} onChange={(e) => e.target.files && void uploadFiles(e.target.files)} />
            <Button variant="primary" icon={<Upload className="size-4" />} unavailable={blocked} loading={uploading.length > 0} onClick={() => fileInput.current?.click()}>
              {t("Upload documents")}
            </Button>
          </>
        }
      />

      {list.error && <div className="mb-4"><ErrorBox message={list.error} onRetry={list.reload} /></div>}

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-5">
          <div
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            className={cx("card flex flex-col items-center justify-center border-dashed px-6 py-7 text-center transition-colors", dragging && "!border-accent bg-accent/5")}
          >
            <Upload className="mb-2 size-5 text-muted" />
            <p className="text-sm text-soft">{t(blocked ? "Uploading needs the operator role." : "Drop files here, or use the Upload button")}</p>
            <p className="mt-1 text-xs text-muted">
              {t(d ? `${d.limits.extensions.map((x) => x.toUpperCase()).join(", ")} · up to ${d.limits.max_upload_mb} MB each. The file type is checked from its content, not its name.` : "…")}
            </p>
            {uploading.length > 0 && <p className="mt-2 text-xs text-cyan">{t("Uploading:")}{" "}{uploading.join(", ")}</p>}
          </div>
          {uploadErrors.map((e) => <Notice key={e} tone="bad">{e}</Notice>)}

          <Card>
            <CardHeader title={t("Semantic search")} subtitle={t("Finds passages by meaning, in English or Arabic. Results show the document, page and similarity score.")} />
            <form onSubmit={search} className="flex gap-3 p-4">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted" />
                <input className="input ps-9" dir="auto" placeholder={t("e.g. termination notice period")} value={query} onChange={(e) => setQuery(e.target.value)} aria-label={t("Search query")} />
              </div>
              <Button type="submit" loading={searching} disabled={query.trim().length < 2}>{t("Search")}</Button>
              {hits && <Button type="button" variant="ghost" onClick={() => { setHits(null); setQuery(""); }}>{t("Clear")}</Button>}
            </form>
            {searchError && <div className="px-4 pb-4"><Notice tone="bad">{searchError}</Notice></div>}
            {hits && hits.length === 0 && <Empty title={t("No passages found")} body={t("Either no processed document matches, or none has been uploaded yet.")} />}
            {hits && hits.length > 0 && (
              <ul className="space-y-2 px-4 pb-4">
                {hits.map((h) => (
                  <li key={h.chunk_id}>
                    <button onClick={() => setOpenId(h.document_id)} className="w-full rounded-xl border border-line bg-black/20 p-3 text-start hover:border-line2">
                      <div className="mb-1.5 flex flex-wrap items-center gap-2 text-[12px]">
                        <FileSearch className="size-3.5 text-accent" />
                        <span className="font-medium text-fg">{h.document_name}</span>
                        {h.page && <Badge>{t("page")}{" "}{h.page}</Badge>}
                        {h.section && <Badge>{h.section}</Badge>}
                        <Badge>{t("passage")}{" "}{h.chunk_index + 1}</Badge>
                        <span className="num ms-auto text-muted" title={t("Cosine similarity between the query and the passage")}>{t("score")}{" "}{h.score.toFixed(3)}</span>
                      </div>
                      <p className="line-clamp-3 text-[13px] leading-relaxed text-soft" dir="auto">{h.text}</p>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <CardHeader
              title={t("Library")}
              subtitle={t(d ? `${d.documents.length} document${d.documents.length === 1 ? "" : "s"}` : undefined)}
              action={
                <select className="input h-8 w-auto py-0 text-xs" value={type} onChange={(e) => setType(e.target.value)} aria-label={t("Filter by type")}>
                  <option value="">{t("All types")}</option>
                  {d?.doc_types.map((row) => <option key={row} value={row}>{t(titleCase(row))}</option>)}
                </select>
              }
            />
            {list.loading && !d && <Loading />}
            {d && d.documents.length === 0 && <Empty icon={<FileText className="size-6" />} title={t(type ? "No documents of this type" : "The library is empty")} body={t(type ? undefined : "Upload a contract, policy, invoice or report to make it searchable by the agents.")} />}
            {d && d.documents.length > 0 && (
              <div className="overflow-x-auto">
                <table className="tbl">
                  <thead><tr><th>{t("Document")}</th><th>{t("Status")}</th><th>{t("Type")}</th><th>{t("Size")}</th><th>{t("Passages")}</th><th>{t("Uploaded")}</th><th /></tr></thead>
                  <tbody>
                    {d.documents.map((doc) => (
                      <tr key={doc.id} className="clickable" onClick={() => setOpenId(doc.id)}>
                        <td className="max-w-[320px]">
                          <div className="truncate font-medium text-fg">{doc.filename}</div>
                          {doc.error && <div className="truncate text-[11px] text-bad" title={t(doc.error)}>{t(doc.error)}</div>}
                        </td>
                        <td><StatusPill status={doc.status} /></td>
                        <td>
                          <div className="flex flex-wrap items-center gap-1.5">
                            {doc.doc_type ? t(titleCase(doc.doc_type)) : "–"}
                            <ClassifiedBy doc={doc} />
                          </div>
                        </td>
                        <td className="num whitespace-nowrap"><span dir="ltr">{bytes(doc.size_bytes)}</span></td>
                        <td className="num">{doc.chunk_count || "–"}</td>
                        <td className="whitespace-nowrap text-muted">{dateTime(doc.created_at)}</td>
                        <td className="whitespace-nowrap text-end" onClick={(e) => e.stopPropagation()}>
                          <Button size="sm" variant="ghost" aria-label={t("Reprocess")} title={t("Extract, classify and embed again")} icon={<RefreshCw className="size-3.5" />} unavailable={t(blocked ?? (doc.status === "processing" ? "Already processing." : undefined))} onClick={() => void reprocess(doc)} />
                          <Button size="sm" variant="ghost" aria-label={t("Delete")} icon={<Trash2 className="size-3.5" />} unavailable={blocked} onClick={() => setDeleting(doc)} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>

        <div className="space-y-5">
          <Card>
            <CardHeader title={t("By type")} subtitle={t("Processed documents")} />
            <div className="p-4">
              {typeData.length === 0 ? (
                <Empty title={t("Nothing processed yet")} />
              ) : (
                <>
                  <Donut data={typeData} unit="docs" />
                  <ul className="mt-2 space-y-1.5 text-[12.5px]">
                    {typeData.map((row) => (
                      <li key={row.name} className="flex items-center gap-2 text-soft">
                        <span className="size-2 rounded-full" style={{ background: row.color }} /> {t(row.name)}
                        <span className="num ms-auto text-muted">{row.value}</span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          </Card>
          <Card>
            <CardHeader title={t("How documents are processed")} />
            <div className="space-y-1 p-5">
              <KV k={t("Embedding model")}><span className="break-all font-mono text-[11.5px]">{d?.embedding_model ?? "…"}</span></KV>
              <KV k={t("Runs")}>
                {t(d?.embedding_model?.startsWith("local:")
                  ? "On this computer"
                  : d?.embedding_model?.startsWith("openai:")
                    ? "OpenAI API"
                    : d?.embedding_model?.startsWith("test:")
                      ? "Test substitute (not a real model)"
                      : (d?.embedding_model ?? "…"))}
              </KV>
              {d?.embedding_idle_s != null && (
                <KV k={t("Model memory")}>{t(d.embedding_idle_s > 0 ? `Loaded on demand, freed after ${Math.round(d.embedding_idle_s / 60)} idle min` : "Kept loaded")}</KV>
              )}
              <KV k={t("Scanned PDFs")}>{t("Not supported (no OCR)")}</KV>
              <p className="pt-2 text-[12px] leading-relaxed text-muted">
                {t("With an AI key configured, a model classifies each document; otherwise keyword rules are used and the document is labelled “Keyword rules”.")}
              </p>
              {d?.embedding_idle_s ? (
                <p className="text-[12px] leading-relaxed text-muted">
                  {t("To save memory the local model (about 1 GB) runs only when needed. The first upload or search after a quiet period waits about 10 seconds while it loads.")}
                </p>
              ) : null}
            </div>
          </Card>
        </div>
      </div>

      <DocumentDrawer id={openId} onClose={() => setOpenId(null)} />
      <Modal
        open={deleting !== null}
        onClose={() => setDeleting(null)}
        title={t("Delete this document?")}
        footer={
          <>
            <Button onClick={() => setDeleting(null)}>{t("Cancel")}</Button>
            <Button variant="danger" onClick={() => void remove()}>{t("Delete document")}</Button>
          </>
        }
      >
        <p className="text-sm text-soft">“{deleting?.filename}{t("”, its passages and embeddings are removed permanently. Agents can no longer cite it.")}</p>
      </Modal>
    </>
  );
}

function DocumentDrawer({ id, onClose }: { id: string | null; onClose: () => void }) {
  const { t } = useT();
  const doc = useApi<DocumentRow>(id ? `/api/documents/${id}` : null);
  useLiveRefresh(doc.reload, ["document.status"], 300);
  const d = doc.data;
  const meta = d?.meta ?? {};
  const list = (v: unknown) => (Array.isArray(v) && v.length ? (v as string[]).join(" · ") : null);
  return (
    <Drawer open={id !== null} onClose={onClose} title={t(d?.filename ?? "Document")} subtitle={d && <span className="flex flex-wrap items-center gap-2"><StatusPill status={d.status} /><ClassifiedBy doc={d} /></span>}>
      {doc.error && <ErrorBox message={doc.error} onRetry={doc.reload} />}
      {!d && doc.loading && <Loading />}
      {d && (
        <div className="space-y-5">
          {d.error && <Notice tone="bad" title={t("Processing failed")}>{d.error}</Notice>}
          {meta.classification_note && <Notice tone="warn">{String(meta.classification_note)}</Notice>}
          {meta.summary && (
            <div>
              <div className="label mb-1.5">{t("Summary (AI generated)")}</div>
              <p className="text-[13px] leading-relaxed text-soft" dir="auto">{String(meta.summary)}</p>
            </div>
          )}
          <div>
            <KV k={t("Type")}>{t(d.doc_type ? `${titleCase(d.doc_type)}${d.classification_confidence != null ? ` (${Math.round(d.classification_confidence * 100)}% confidence)` : ""}` : "–")}</KV>
            <KV k={t("Title")}>{meta.title || "–"}</KV>
            <KV k={t("Language")}>{meta.language || "–"}</KV>
            <KV k={t("Pages")}>{d.page_count ?? "–"}</KV>
            <KV k={t("Words")}>{meta.word_count?.toLocaleString?.() ?? "–"}</KV>
            <KV k={t("Passages")}>{d.chunk_count}</KV>
            {list(meta.parties) && <KV k={t("Parties")}>{list(meta.parties)}</KV>}
            {list(meta.key_dates) && <KV k={t("Key dates")}>{list(meta.key_dates)}</KV>}
            {list(meta.key_amounts) && <KV k={t("Key amounts")}>{list(meta.key_amounts)}</KV>}
            {list(meta.dates_found) && <KV k={t("Dates found in text")}>{list(meta.dates_found)}</KV>}
            {list(meta.amounts_found) && <KV k={t("Amounts found in text")}>{list(meta.amounts_found)}</KV>}
            <KV k={t("Processed")}>{dateTime(d.processed_at)}</KV>
          </div>
          <div>
            <div className="label mb-2">{t("Passages (")}{d.chunks?.length ?? 0})</div>
            {(d.chunks?.length ?? 0) === 0 && <Empty title={t("No passages")} body={t("Passages appear once processing succeeds.")} />}
            <ol className="space-y-2">
              {d.chunks?.map((c) => (
                <li key={c.id} className="rounded-xl border border-line bg-black/20 p-3">
                  <div className="mb-1 flex gap-2 text-[11px] text-muted">
                    <span>#{c.chunk_index + 1}</span>
                    {c.page && <span>{t("page")}{" "}{c.page}</span>}
                    {c.section && <span>{c.section}</span>}
                  </div>
                  <p className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-soft" dir="auto">{c.text}</p>
                </li>
              ))}
            </ol>
          </div>
        </div>
      )}
    </Drawer>
  );
}
