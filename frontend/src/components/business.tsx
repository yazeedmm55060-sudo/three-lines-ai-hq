"use client";

// Pieces shared by the business workspaces (Finance, HR, Legal, Odoo, Documents).

import { MessageSquare, Search } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { fullNumber, titleCase } from "@/lib/format";
import type { DocumentRow } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { AgentAvatar, Badge, Button, DemoBadge, Empty, ErrorBox, Loading, StatusPill } from "./ui";
import { useT } from "@/lib/i18n";

export function ClassifiedBy({ doc }: { doc: Pick<DocumentRow, "classification_method"> }) {
  const { t } = useT();
  if (!doc.classification_method) return null;
  return doc.classification_method === "llm" ? (
    <Badge tone="accent" title={t("Classified by the configured AI model.")}>{t("AI classified")}</Badge>
  ) : (
    <Badge tone="warn" title={t("Classified by keyword rules because no AI provider was available. Treat the type as a guess.")}>{t("Keyword rules")}</Badge>
  );
}

/** Where the numbers on a workspace come from, stated on the page itself. */
export function SourceBadge({ source }: { source?: string | null }) {
  const { t } = useT();
  if (!source) return null;
  return source.includes("mock") ? (
    <span className="flex items-center gap-2">
      <DemoBadge />
      <span className="hidden text-xs text-muted sm:inline">{t("Odoo demo adapter, not a real server")}</span>
    </span>
  ) : (
    <Badge tone="ok" title={t("Read live from the configured Odoo server.")}>{t("Live Odoo")}</Badge>
  );
}

/** Opens the Command Center with a draft the user can edit before sending. Nothing is sent automatically. */
export function AskAgent({ agent, prompt, label }: { agent: string; prompt: string; label: string }) {
  const { t } = useT();
  // The prompt lands in the command box, so it goes in the interface language like everything else.
  return (
    <Link href={`/command?prompt=${encodeURIComponent(t(prompt))}`}>
      <Button icon={<AgentAvatar agent={agent} size={20} />}>
        <MessageSquare className="size-3.5" /> {label}
      </Button>
    </Link>
  );
}

export interface Column {
  key: string;
  label: string;
  kind?: "text" | "money" | "date" | "status" | "number";
}

function cell(row: Record<string, any>, col: Column) {
  const v = row[col.key];
  if (v === null || v === undefined || v === "") return <span className="text-muted">–</span>;
  if (col.kind === "status") return <StatusPill status={String(v)} />;
  if (col.kind === "money") return <span className="num whitespace-nowrap">{fullNumber(Number(v))} <span className="text-[11px] text-muted">{row.currency ?? ""}</span></span>;
  if (col.kind === "number") return <span className="num">{fullNumber(Number(v))}</span>;
  if (col.kind === "date") return <span className="num whitespace-nowrap">{String(v).slice(0, 10)}</span>;
  return <Translated text={String(v)} />;
}

/** Data values such as departments, categories and payment states have Arabic labels; names stay as stored. */
function Translated({ text }: { text: string }) {
  const { t } = useT();
  return <span dir="auto">{t(text)}</span>;
}

export const ODOO_COLUMNS: Record<string, Column[]> = {
  employees: [
    { key: "name", label: "Name" }, { key: "job_title", label: "Job title" }, { key: "department", label: "Department" },
    { key: "manager", label: "Manager" }, { key: "hire_date", label: "Hired", kind: "date" }, { key: "employment_type", label: "Type" },
  ],
  invoices: [
    { key: "number", label: "Number" }, { key: "type", label: "Type" }, { key: "partner", label: "Partner" },
    { key: "date", label: "Date", kind: "date" }, { key: "due_date", label: "Due", kind: "date" },
    { key: "amount_total", label: "Total", kind: "money" }, { key: "amount_due", label: "Open", kind: "money" },
    { key: "state", label: "State", kind: "status" }, { key: "payment_state", label: "Payment" },
  ],
  expenses: [
    { key: "employee", label: "Employee" }, { key: "description", label: "Description" }, { key: "category", label: "Category" },
    { key: "date", label: "Date", kind: "date" }, { key: "amount", label: "Amount", kind: "money" }, { key: "state", label: "State", kind: "status" },
  ],
  customers: [
    { key: "name", label: "Customer" }, { key: "city", label: "City" }, { key: "country", label: "Country" },
    { key: "email", label: "Email" }, { key: "category", label: "Sector" }, { key: "total_invoiced", label: "Invoiced", kind: "number" },
  ],
  vendors: [
    { key: "name", label: "Vendor" }, { key: "city", label: "City" }, { key: "country", label: "Country" },
    { key: "email", label: "Email" }, { key: "category", label: "Category" },
  ],
  projects: [
    { key: "name", label: "Project" }, { key: "customer", label: "Customer" }, { key: "manager", label: "Manager" },
    { key: "start_date", label: "Start", kind: "date" }, { key: "deadline", label: "Deadline", kind: "date" },
    { key: "stage", label: "Stage" }, { key: "progress", label: "Progress %", kind: "number" },
  ],
  sales_orders: [
    { key: "number", label: "Order" }, { key: "customer", label: "Customer" }, { key: "date", label: "Date", kind: "date" },
    { key: "amount_total", label: "Total", kind: "money" }, { key: "state", label: "State", kind: "status" },
  ],
  purchase_orders: [
    { key: "number", label: "Order" }, { key: "vendor", label: "Vendor" }, { key: "date", label: "Date", kind: "date" },
    { key: "expected_date", label: "Expected", kind: "date" }, { key: "amount_total", label: "Total", kind: "money" },
    { key: "state", label: "State", kind: "status" },
  ],
};

/** Server-side searchable view of one Odoo resource (GET /api/odoo/{resource}). */
export function OdooRecords({ resource, pageSize = 25 }: { resource: string; pageSize?: number }) {
  const { t } = useT();
  const [input, setInput] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  useEffect(() => {
    const t = setTimeout(() => {
      setSearch(input.trim());
      setOffset(0);
    }, 300);
    return () => clearTimeout(t);
  }, [input]);
  useEffect(() => {
    setInput("");
    setSearch("");
    setOffset(0);
  }, [resource]);

  const qs = new URLSearchParams({ limit: String(pageSize), offset: String(offset) });
  if (search) qs.set("search", search);
  const data = useApi<{ total: number; mode: string; records: Record<string, any>[] }>(`/api/odoo/${resource}?${qs}`);
  const columns = ODOO_COLUMNS[resource] ?? [];
  const rows = data.data?.records ?? [];
  // `total` counts the whole resource, so it only bounds paging when no search filters the rows.
  const atEnd = rows.length < pageSize || (!search && data.data !== null && offset + rows.length >= data.data.total);

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 border-b border-line/70 px-5 py-3">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted" />
          <input className="input ps-9" placeholder={t(`Search ${titleCase(resource).toLowerCase()}…`)} value={input} onChange={(e) => setInput(e.target.value)} aria-label={t(`Search ${resource}`)} />
        </div>
        {data.data?.mode === "mock" && <DemoBadge />}
        <span className="num text-xs text-muted">{t(data.data ? `${data.data.total} total${data.data.mode === "mock" ? " (demo)" : " in Odoo"}` : "")}</span>
      </div>
      {data.error && <div className="p-4"><ErrorBox message={data.error} onRetry={data.reload} /></div>}
      {data.loading && !data.data && <Loading />}
      {data.data && rows.length === 0 && <Empty title={t(search ? "No records match" : "No records")} />}
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="tbl">
            <thead><tr>{columns.map((c) => <th key={c.key}>{t(c.label)}</th>)}</tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>{columns.map((c) => <td key={c.key} className="max-w-[280px] truncate">{cell(r, c)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex items-center justify-between px-5 py-3 text-xs text-muted">
        <span className="num">{rows.length ? `${offset + 1}–${offset + rows.length}` : "0"}{t(search ? " (filtered)" : "")}</span>
        <div className="flex gap-2">
          <Button size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - pageSize))}>{t("Previous")}</Button>
          <Button size="sm" disabled={atEnd} onClick={() => setOffset(offset + pageSize)}>{t("Next")}</Button>
        </div>
      </div>
    </div>
  );
}
