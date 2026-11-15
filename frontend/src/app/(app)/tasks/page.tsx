"use client";

import { GitBranch, Search } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { TASK_EVENTS, TaskDrawer } from "@/components/workflow";
import { AgentChip, Bar, Button, Card, Empty, ErrorBox, Loading, PageHeader, StatusPill, cx } from "@/components/ui";
import { agentLabel } from "@/lib/agents";
import { compact, duration, elapsed, timeAgo } from "@/lib/format";
import { useLiveRefresh, useNow } from "@/lib/live";
import type { Task } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { useT } from "@/lib/i18n";

const STATUSES = ["running", "pending", "completed", "failed", "cancelled", "skipped"];
const AGENTS = ["finance", "hr", "legal", "documents", "operations"];

export default function TasksPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Tasks />
    </Suspense>
  );
}

function Tasks() {
  const { t } = useT();
  const router = useRouter();
  const params = useSearchParams();
  const status = params.get("status") ?? "";
  const agent = params.get("agent") ?? "";
  const [query, setQuery] = useState("");
  const [taskId, setTaskId] = useState<string | null>(null);

  const qs = new URLSearchParams({ limit: "300" });
  if (status) qs.set("status", status);
  if (agent) qs.set("agent", agent);
  const tasks = useApi<Task[]>(`/api/tasks?${qs}`);
  const all = useApi<Task[]>("/api/tasks?limit=300"); // for the status totals
  useLiveRefresh(() => {
    tasks.reload();
    all.reload();
  }, TASK_EVENTS, 300);

  const setFilter = (key: string, value: string) => {
    const next = new URLSearchParams(params.toString());
    if (value) next.set(key, value);
    else next.delete(key);
    router.replace(`/tasks${next.size ? `?${next}` : ""}`);
  };

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const t of all.data ?? []) c[t.status] = (c[t.status] ?? 0) + 1;
    return c;
  }, [all.data]);
  const total = all.data?.length ?? 0;

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = tasks.data ?? [];
    if (!q) return list;
    return list.filter((row) => row.title.toLowerCase().includes(q) || (row.workflow_request ?? "").toLowerCase().includes(q) || (row.error ?? "").toLowerCase().includes(q));
  }, [tasks.data, query]);
  const now = useNow(rows.some((row) => row.status === "running"));

  return (
    <>
      <PageHeader title={t("Task Manager")} description={t("Every task the CEO assigned or one agent asked of another, updating as it happens. Click a task for its brief, report, evidence check and tool calls.")} />

      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {STATUSES.map((s) => (
          <button
            key={s}
            onClick={() => setFilter("status", status === s ? "" : s)}
            aria-pressed={status === s}
            className={cx("card px-4 py-3 text-start transition-colors hover:border-line2", status === s && "!border-accent/60 shadow-glow")}
          >
            <div className="flex items-center justify-between">
              <StatusPill status={s} />
              <span className="num text-lg font-semibold text-fg">{counts[s] ?? 0}</span>
            </div>
            <div className="mt-2.5"><Bar value={counts[s] ?? 0} max={Math.max(1, total)} color={s === "failed" ? "var(--color-bad)" : s === "completed" ? "var(--color-ok)" : s === "running" ? "var(--color-cyan)" : "var(--color-muted)"} /></div>
          </button>
        ))}
      </div>

      <Card>
        <div className="flex flex-wrap items-center gap-3 border-b border-line/70 px-5 py-3">
          <div className="relative min-w-[220px] flex-1">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted" />
            <input className="input ps-9" placeholder={t("Filter by title, request or error…")} value={query} onChange={(e) => setQuery(e.target.value)} aria-label={t("Filter tasks")} />
          </div>
          <select className="input w-auto" value={agent} onChange={(e) => setFilter("agent", e.target.value)} aria-label={t("Agent")}>
            <option value="">{t("All agents")}</option>
            {AGENTS.map((a) => <option key={a} value={a}>{t(agentLabel(a))}</option>)}
          </select>
          <select className="input w-auto" value={status} onChange={(e) => setFilter("status", e.target.value)} aria-label={t("Status")}>
            <option value="">{t("All statuses")}</option>
            {STATUSES.map((s) => <option key={s} value={s}>{t(s)}</option>)}
          </select>
          {(status || agent || query) && <Button size="sm" variant="ghost" onClick={() => { setQuery(""); router.replace("/tasks"); }}>{t("Clear")}</Button>}
          <span className="num ms-auto text-xs text-muted">{rows.length} {t("shown")}{t(total >= 300 ? " (latest 300)" : "")}</span>
        </div>

        {tasks.error && <div className="p-4"><ErrorBox message={tasks.error} onRetry={tasks.reload} /></div>}
        {tasks.loading && !tasks.data && <Loading />}
        {tasks.data && rows.length === 0 && (
          <Empty
            title={t(total === 0 ? "No tasks yet" : "No tasks match these filters")}
            body={t(total === 0 ? "Tasks are created when the CEO agent delegates a request. Nothing is listed until a real request runs." : undefined)}
            action={total === 0 ? <Link href="/command"><Button variant="primary" size="sm">{t("Open Command Center")}</Button></Link> : undefined}
          />
        )}
        {rows.length > 0 && (
          <div className="overflow-x-auto">
            <table className="tbl">
              <thead>
                <tr><th>{t("Status")}</th><th>{t("Agent")}</th><th>{t("Task")}</th><th>{t("From")}</th><th>{t("Request")}</th><th>{t("Time")}</th><th>{t("Tokens")}</th><th>{t("Created")}</th></tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id} className="clickable" onClick={() => setTaskId(row.id)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setTaskId(row.id)}>
                    <td><StatusPill status={row.status} />{row.attempt > 1 && <span className="ms-1.5 text-[11px] text-muted">×{row.attempt}</span>}</td>
                    <td><AgentChip agent={row.agent_key} /></td>
                    <td className="max-w-[340px]">
                      <div className="truncate text-fg" dir="auto">{t(row.title)}</div>
                      {row.error && <div className="truncate text-[11px] text-bad">{t(row.error)}</div>}
                    </td>
                    <td className="whitespace-nowrap">
                      {row.origin === "agent_request" ? <span className="inline-flex items-center gap-1 text-cyan"><GitBranch className="size-3" />{t(agentLabel(row.requested_by))}</span> : t("CEO")}
                    </td>
                    <td className="max-w-[260px]">
                      <Link href={`/workflows?id=${row.workflow_id}`} onClick={(e) => e.stopPropagation()} className="block truncate text-muted hover:text-accent" dir="auto">{row.workflow_request}</Link>
                    </td>
                    <td className="num whitespace-nowrap">{row.started_at ? duration(elapsed(row.started_at, row.finished_at, now)) : "–"}</td>
                    <td className="num whitespace-nowrap">{row.input_tokens + row.output_tokens ? compact(row.input_tokens + row.output_tokens) : "–"}</td>
                    <td className="whitespace-nowrap text-muted">{timeAgo(row.created_at, now)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <TaskDrawer taskId={taskId} onClose={() => setTaskId(null)} />
    </>
  );
}
