"use client";

import { FileSearch, Scale, Search } from "lucide-react";
import Link from "next/link";
import { useMemo, useState, type FormEvent } from "react";
import { AskAgent, ClassifiedBy, OdooRecords } from "@/components/business";
import { TaskDrawer } from "@/components/workflow";
import { Badge, Button, Card, CardHeader, Empty, ErrorBox, Loading, Notice, PageHeader, Stat, StatusPill, Tabs } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { dateTime, timeAgo, titleCase } from "@/lib/format";
import { useLiveRefresh } from "@/lib/live";
import type { DocumentRow, SearchHit, Task, ToolCall } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { useT } from "@/lib/i18n";

const LEGAL_TYPES = ["contract", "legal_notice", "hr_policy"];

export default function LegalPage() {
  const { t } = useT();
  const docs = useApi<{ documents: DocumentRow[] }>("/api/documents");
  const activity = useApi<{ tasks: Task[]; tool_calls: ToolCall[] }>("/api/agents/legal/activity?limit=30");
  const [query, setQuery] = useState("");
  const [scope, setScope] = useState("contract");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [taskId, setTaskId] = useState<string | null>(null);
  const [parties, setParties] = useState<"customers" | "vendors">("customers");

  useLiveRefresh(() => {
    docs.reload();
    activity.reload();
  }, ["document.status", "task.updated"], 500);

  const legalDocs = useMemo(() => (docs.data?.documents ?? []).filter((d) => d.status === "ready" && LEGAL_TYPES.includes(d.doc_type ?? "")), [docs.data]);
  const count = (row: string) => legalDocs.filter((d) => d.doc_type === row).length;

  async function search(e: FormEvent) {
    e.preventDefault();
    if (query.trim().length < 2) return;
    setSearching(true);
    setError(null);
    try {
      const r = await api.post<{ results: SearchHit[] }>("/api/documents/search", { query: query.trim(), top_k: 8, doc_type: scope || null });
      setHits(r.results);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSearching(false);
    }
  }

  return (
    <>
      <PageHeader
        title={t("Legal Workspace")}
        description={t("Contracts, notices and policies from the Document Center, clause search, and the Legal agent's reviews.")}
        actions={<AskAgent agent="legal" label={t("Ask the Legal agent")} prompt="Review our uploaded contracts: list termination rights, payment terms and any clause that exposes us to risk. Cite each clause." />}
      />

      <div className="space-y-5">
        <Notice tone="info" title={t("Decision support, not legal advice")}>
          {t("The Legal agent analyses the documents you upload and cites the passages it relied on. Statements without a citation are labelled as assumptions. Have a qualified lawyer review anything you act on.")}
        </Notice>

        <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
          <Stat label={t("Contracts")} value={count("contract")} sub="Processed and searchable" icon={<Scale className="size-4" />} tone="warn" />
          <Stat label={t("Legal notices")} value={count("legal_notice")} sub="Processed and searchable" />
          <Stat label={t("Policies")} value={count("hr_policy")} sub="Processed and searchable" tone="info" />
          <Stat label={t("Legal agent reviews")} value={activity.data?.tasks.length ?? "–"} sub="Recent task runs" tone="accent" />
        </div>

        <Card>
          <CardHeader title={t("Clause search")} subtitle={t("Semantic search limited to one document type")} />
          <form onSubmit={search} className="flex flex-wrap gap-3 p-4">
            <div className="relative min-w-[240px] flex-1">
              <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted" />
              <input className="input ps-9" dir="auto" placeholder={t("e.g. liability cap, governing law, notice period")} value={query} onChange={(e) => setQuery(e.target.value)} aria-label={t("Clause search")} />
            </div>
            <select className="input w-auto" value={scope} onChange={(e) => setScope(e.target.value)} aria-label={t("Document type")}>
              {LEGAL_TYPES.map((row) => <option key={row} value={row}>{t(titleCase(row))}</option>)}
              <option value="">{t("All document types")}</option>
            </select>
            <Button type="submit" loading={searching} disabled={query.trim().length < 2}>{t("Search")}</Button>
          </form>
          {error && <div className="px-4 pb-4"><Notice tone="bad">{error}</Notice></div>}
          {hits && hits.length === 0 && <Empty title={t("No matching clause")} body={t("No processed document of this type contains a similar passage.")} />}
          {hits && hits.length > 0 && (
            <ul className="space-y-2 px-4 pb-4">
              {hits.map((h) => (
                <li key={h.chunk_id} className="rounded-xl border border-line bg-black/20 p-3">
                  <div className="mb-1.5 flex flex-wrap items-center gap-2 text-[12px]">
                    <FileSearch className="size-3.5 text-warn" />
                    <span className="font-medium text-fg">{h.document_name}</span>
                    {h.page && <Badge>{t("page")}{" "}{h.page}</Badge>}
                    <Badge>{t("passage")}{" "}{h.chunk_index + 1}</Badge>
                    <span className="num ms-auto text-muted">{t("score")}{" "}{h.score.toFixed(3)}</span>
                  </div>
                  <p className="text-[13px] leading-relaxed text-soft" dir="auto">{h.text}</p>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
          <Card>
            <CardHeader title={t("Legal documents")} subtitle={t("Contracts, notices and policies")} action={<Link href="/documents" className="text-xs text-accent hover:underline">{t("Document Center")}</Link>} />
            {docs.error && <div className="p-4"><ErrorBox message={docs.error} onRetry={docs.reload} /></div>}
            {docs.loading && !docs.data && <Loading />}
            {docs.data && legalDocs.length === 0 && (
              <Empty icon={<Scale className="size-6" />} title={t("No legal documents yet")} body={t("Upload contracts or notices in the Document Center. They appear here once processed and classified.")} action={<Link href="/documents"><Button size="sm" variant="primary">{t("Upload documents")}</Button></Link>} />
            )}
            <ul className="divide-y divide-line/60">
              {legalDocs.map((d) => (
                <li key={d.id} className="px-5 py-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[13px] font-medium text-fg">{d.filename}</span>
                    <Badge tone="warn">{t(titleCase(d.doc_type))}</Badge>
                    <ClassifiedBy doc={d} />
                  </div>
                  <div className="mt-1 text-[11px] text-muted">
                    {d.meta?.title ? `${d.meta.title} · ` : ""}{d.chunk_count} {t("passages ·")}{" "}{dateTime(d.created_at)}
                  </div>
                  {Array.isArray(d.meta?.parties) && d.meta.parties.length > 0 && <div className="mt-1 text-[11px] text-soft">{t("Parties:")}{" "}{d.meta.parties.join(" · ")}</div>}
                </li>
              ))}
            </ul>
          </Card>

          <Card>
            <CardHeader title={t("Legal agent reviews")} subtitle={t("Click a review for its risks, findings and citations")} />
            {activity.error && <div className="p-4"><ErrorBox message={activity.error} onRetry={activity.reload} /></div>}
            {activity.loading && !activity.data && <Loading />}
            {activity.data && activity.data.tasks.length === 0 && <Empty title={t("The Legal agent has not run yet")} body={t("Ask it a question with the button above. Its reviews are listed here with their evidence checks.")} />}
            <ul className="divide-y divide-line/60">
              {activity.data?.tasks.map((row) => (
                <li key={row.id}>
                  <button className="flex w-full items-center gap-3 px-5 py-3 text-start hover:bg-white/[0.035]" onClick={() => setTaskId(row.id)}>
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[13px] text-fg" dir="auto">{t(row.title)}</div>
                      <div className="text-[11px] text-muted">{timeAgo(row.created_at)}</div>
                    </div>
                    <StatusPill status={row.status} />
                  </button>
                </li>
              ))}
            </ul>
          </Card>
        </div>

        <Card>
          <div className="flex items-center justify-between gap-3 px-5 pt-4">
            <div>
              <h2 className="text-[15px] font-semibold">{t("Counterparties")}</h2>
              <p className="text-xs text-muted">{t("Customers and vendors from Odoo, the parties your contracts are with")}</p>
            </div>
            <Tabs value={parties} onChange={setParties} tabs={[{ id: "customers", label: t("Customers") }, { id: "vendors", label: t("Vendors") }]} />
          </div>
          <OdooRecords resource={parties} pageSize={10} />
        </Card>
      </div>
      <TaskDrawer taskId={taskId} onClose={() => setTaskId(null)} />
    </>
  );
}
