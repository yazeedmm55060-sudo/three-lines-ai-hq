"use client";

// Shared views of real workflow data: agent reports, task lists, the execution trace,
// tool calls, and the live hooks that keep them current.

import { ChevronRight, Coins, FileSearch, GitBranch, Wrench } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { agentColor, agentLabel } from "@/lib/agents";
import { api, errorMessage } from "@/lib/api";
import { clock, compact, duration, elapsed, titleCase } from "@/lib/format";
import { useDebounced, useLiveEvent, useLiveRefresh, useNow } from "@/lib/live";
import type { AgentReport, LiveEvent, Step, Task, TaskValidation, ToolCall } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { AgentAvatar, AgentChip, Badge, BasisBadge, Drawer, Empty, ErrorBox, KV, Loading, Notice, StatusPill, cx } from "./ui";
import { useT } from "@/lib/i18n";

export const TASK_EVENTS = ["task.updated", "workflow.started", "workflow.finished", "workflow.plan"];

/** Tasks running right now, keyed by agent. Server state, refreshed by live events. */
export function useRunningTasks(): { byAgent: Record<string, Task>; all: Task[] } {
  const running = useApi<Task[]>("/api/tasks?status=running&limit=50");
  useLiveRefresh(running.reload, TASK_EVENTS, 250);
  return useMemo(() => {
    const all = running.data ?? [];
    const byAgent: Record<string, Task> = {};
    for (const t of all) if (!byAgent[t.agent_key]) byAgent[t.agent_key] = t;
    return { byAgent, all };
  }, [running.data]);
}

/** Edge ids that carried an agent message in the last few seconds. */
export function usePulses(workflowId?: string | null): Record<string, number> {
  const [pulses, setPulses] = useState<Record<string, number>>({});
  const timers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  const mark = useCallback((id: string) => {
    setPulses((p) => ({ ...p, [id]: Date.now() }));
    clearTimeout(timers.current[id]);
    timers.current[id] = setTimeout(() => {
      setPulses((p) => {
        const next = { ...p };
        delete next[id];
        return next;
      });
    }, 3500);
  }, []);
  useLiveEvent(
    (e: LiveEvent) => {
      if (workflowId && e.workflow_id !== workflowId) return;
      if (e.type === "workflow.started") return mark("user->ceo");
      if (!e.sender || !e.recipient) return;
      const forward = e.kind === "assign" || e.kind === "request";
      mark(forward ? `${e.sender}->${e.recipient}` : `${e.recipient}->${e.sender}`);
    },
    ["agent.message", "workflow.started"],
  );
  useEffect(() => () => Object.values(timers.current).forEach(clearTimeout), []);
  return pulses;
}

// ------------------------------------------------------------------ agent report
export function ReportView({ report, validation }: { report: AgentReport; validation?: TaskValidation | null }) {
  const { t } = useT();
  const findings = report.findings ?? [];
  const extras = Object.entries(report).filter(
    ([k, v]) => !["summary", "findings", "metrics", "recommendations", "open_questions", "confidence"].includes(k) && Array.isArray(v) && v.length > 0,
  );
  return (
    <div className="space-y-4 text-[13px]">
      <p className="leading-relaxed text-soft" dir="auto">{report.summary}</p>
      {validation && (
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone="ok">{validation.counts.verified_document} {t("verified")}</Badge>
          <Badge tone="info">{validation.counts.system_data} {t("system data")}</Badge>
          <Badge tone="warn">{validation.counts.assumption} {t("assumptions")}</Badge>
          {report.confidence && <Badge>{t("Confidence:")}{" "}{t(report.confidence)}</Badge>}
          {validation.downgraded > 0 && (
            <Badge tone="bad" title={t("Claims the agent labelled as verified that had no supporting retrieval; the system downgraded them.")}>
              {validation.downgraded} {t("downgraded")}
            </Badge>
          )}
        </div>
      )}
      {validation && validation.notes.length > 0 && (
        <Notice tone="warn" title={t("Validation notes")}>
          <ul className="list-disc space-y-1 ps-4">
            {validation.notes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </Notice>
      )}
      {findings.length > 0 && (
        <div>
          <div className="label mb-2">{t("Findings")}</div>
          <ul className="space-y-2">
            {findings.map((f, i) => (
              <li key={i} className="rounded-xl border border-line bg-black/20 p-3">
                <div className="mb-1.5 flex flex-wrap items-center gap-2">
                  <BasisBadge basis={f.basis} />
                  {f.data_source && <span className="font-mono text-[11px] text-muted">{f.data_source}</span>}
                </div>
                <p className="leading-relaxed text-soft" dir="auto">{f.statement}</p>
                {f.sources && f.sources.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {f.sources.map((s) => (
                      <span key={s.chunk_id} className="inline-flex items-center gap-1 rounded-md border border-line px-1.5 py-0.5 text-[11px] text-muted">
                        <FileSearch className="size-3" />
                        {s.document_name ?? "document"}
                        {t(s.page ? ` · p.${s.page}` : "")}
                      </span>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {(report.metrics?.length ?? 0) > 0 && (
        <div>
          <div className="label mb-2">{t("Metrics")}</div>
          <div className="grid grid-cols-2 gap-2">
            {report.metrics!.map((m, i) => (
              <div key={i} className="rounded-xl border border-line bg-black/20 px-3 py-2">
                <div className="text-[11px] text-muted">{t(m.label)}</div>
                <div className="num text-sm font-semibold text-fg">
                  {t(m.value.toLocaleString("en-US"))} <span className="text-xs font-normal text-muted">{m.unit}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      {extras.map(([key, items]) => (
        <div key={key}>
          <div className="label mb-2">{t(titleCase(key))}</div>
          <ul className="space-y-1.5">
            {(items as unknown[]).map((item, i) => (
              <li key={i} className="rounded-lg border border-line/70 bg-black/15 px-3 py-2 text-soft">
                {typeof item === "string" ? (
                  item
                ) : (
                  <div className="flex flex-wrap gap-x-4 gap-y-1">
                    {Object.entries(item as Record<string, unknown>)
                      .filter(([, v]) => v !== null && v !== "")
                      .map(([k, v]) => (
                        <span key={k}>
                          <span className="text-muted">{t(titleCase(k))}: </span>
                          {String(v)}
                        </span>
                      ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {(report.recommendations?.length ?? 0) > 0 && <BulletBlock title={t("Recommendations")} items={report.recommendations!} />}
      {(report.open_questions?.length ?? 0) > 0 && <BulletBlock title={t("Open questions")} items={report.open_questions!} />}
    </div>
  );
}

function BulletBlock({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <div className="label mb-2">{title}</div>
      <ul className="list-disc space-y-1 ps-5 text-soft" dir="auto">
        {items.map((r, i) => (
          <li key={i}>{r}</li>
        ))}
      </ul>
    </div>
  );
}

// ------------------------------------------------------------------ task list
export function TaskList({ tasks, onOpen, emptyText }: { tasks: Task[]; onOpen?: (t: Task) => void; emptyText?: string }) {
  const { t } = useT();
  const now = useNow(tasks.some((row) => row.status === "running"));
  if (tasks.length === 0) return <Empty title={t(emptyText ?? "No tasks.")} />;
  return (
    <ul className="divide-y divide-line/60">
      {tasks.map((row) => {
        const ms = elapsed(row.started_at, row.finished_at, now);
        return (
          <li key={row.id}>
            <button
              onClick={() => onOpen?.(row)}
              disabled={!onOpen}
              className={cx("flex w-full items-center gap-3 px-5 py-3 text-start transition-colors", onOpen && "hover:bg-white/[0.035]")}
            >
              <AgentAvatar agent={row.agent_key} size={30} active={row.status === "running"} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-[13px] font-medium text-fg" dir="auto">{t(row.title)}</div>
                <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-[11px] text-muted">
                  <span style={{ color: agentColor(row.agent_key) }}>{t(agentLabel(row.agent_key))}</span>
                  {row.origin === "agent_request" && (
                    <span className="inline-flex items-center gap-1">
                      <GitBranch className="size-3" /> {t(`asked by ${agentLabel(row.requested_by)}`)}
                    </span>
                  )}
                  {row.attempt > 1 && <span>{t("attempt")}{" "}{row.attempt}</span>}
                  {ms !== null && row.started_at && <span className="num">{duration(ms)}</span>}
                  {row.input_tokens + row.output_tokens > 0 && <span className="num">{compact(row.input_tokens + row.output_tokens)} {t("tok")}</span>}
                </div>
                {row.error && <div className="mt-1 truncate text-[11px] text-bad">{t(row.error)}</div>}
              </div>
              <StatusPill status={row.status} />
              {onOpen && <ChevronRight className="size-4 text-muted rtl:-scale-x-100" />}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

// ------------------------------------------------------------------ trace + tools
const NODE_LABEL: Record<string, string> = {
  plan: "CEO plans the work",
  dispatch: "Dispatch ready tasks",
  agent: "Agent run",
  validate: "Validate results",
  consolidate: "CEO consolidates",
};

export function TraceTimeline({ steps }: { steps: Step[] }) {
  const { t } = useT();
  const now = useNow(steps.some((s) => s.status === "running"));
  if (steps.length === 0) return <Empty title={t("No execution steps recorded yet.")} />;
  return (
    <ol className="relative space-y-0">
      {steps.map((s, i) => {
        const color = s.status === "ok" ? "var(--color-ok)" : s.status === "running" ? "var(--color-cyan)" : s.status === "cancelled" ? "var(--color-muted)" : "var(--color-bad)";
        const ms = s.duration_ms ?? elapsed(s.started_at, s.finished_at, now);
        const detail = s.detail ?? {};
        return (
          <li key={s.id} className="relative flex gap-3 pb-4 last:pb-0">
            {i < steps.length - 1 && <span className="absolute start-[9px] top-5 h-full w-px bg-line" />}
            <span className={cx("relative z-10 mt-1 size-[19px] shrink-0 rounded-full border-2 bg-panel", s.status === "running" && "live-dot")} style={{ borderColor: color }} />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2 text-[13px]">
                <span className="num text-[11px] text-muted">#{s.seq}</span>
                <span className="font-medium text-fg">{t(NODE_LABEL[s.node] ?? s.node)}</span>
                {s.agent_key && <AgentChip agent={s.agent_key} />}
                <StatusPill status={s.status} />
              </div>
              <div className="mt-1 flex flex-wrap gap-x-3 text-[11px] text-muted">
                <span>{clock(s.started_at)}</span>
                {ms !== null && <span className="num">{duration(ms)}</span>}
                {s.input_tokens + s.output_tokens > 0 && (
                  <span className="num inline-flex items-center gap-1">
                    <Coins className="size-3" />
                    {compact(s.input_tokens)} {t("in /")}{" "}{compact(s.output_tokens)} {t("out")}
                  </span>
                )}
                {typeof detail.model === "string" && <span className="font-mono">{detail.model}</span>}
                {typeof detail.tool_calls === "number" && <span>{detail.tool_calls} {t("tool calls")}</span>}
                {typeof detail.attempt === "number" && detail.attempt > 1 && <span>{t("attempt")}{" "}{detail.attempt}</span>}
                {Array.isArray(detail.tasks) && detail.tasks.length > 0 && <span>{t("tasks:")}{" "}{(detail.tasks as string[]).join(", ")}</span>}
              </div>
              {typeof detail.error === "string" && <div className="mt-1 text-[11px] text-bad">{detail.error}</div>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export function ToolCallList({ calls }: { calls: ToolCall[] }) {
  const { t } = useT();
  const [open, setOpen] = useState<string | null>(null);
  if (calls.length === 0) return <Empty icon={<Wrench className="size-5" />} title={t("No tool calls in this run.")} />;
  return (
    <ul className="space-y-1.5">
      {calls.map((c) => (
        <li key={c.id} className="rounded-xl border border-line bg-black/20">
          <button className="flex w-full items-center gap-2 px-3 py-2 text-start text-[12.5px]" onClick={() => setOpen(open === c.id ? null : c.id)} aria-expanded={open === c.id}>
            <ChevronRight className={cx("size-3.5 text-muted transition-transform rtl:-scale-x-100", open === c.id && "rotate-90 rtl:-rotate-90")} />
            <AgentChip agent={c.agent_key} />
            <span className="font-mono text-fg">{c.tool_name}</span>
            {c.is_error && <Badge tone="bad">{t("error")}</Badge>}
            <span className="num ms-auto text-[11px] text-muted">
              {duration(c.duration_ms)} · {clock(c.created_at)}
            </span>
          </button>
          {open === c.id && (
            <div className="space-y-2 border-t border-line px-3 py-2.5">
              <div>
                <div className="label mb-1">{t("Arguments")}</div>
                <pre className="overflow-x-auto rounded-lg bg-black/40 p-2 font-mono text-[11.5px] text-soft">{JSON.stringify(c.arguments ?? {}, null, 2)}</pre>
              </div>
              <div>
                <div className="label mb-1">{t("Result (first 1,500 characters)")}</div>
                <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded-lg bg-black/40 p-2 font-mono text-[11.5px] text-soft">{c.result_preview}</pre>
              </div>
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ task drawer
export function TaskDrawer({ taskId, onClose }: { taskId: string | null; onClose: () => void }) {
  const { t } = useT();
  const [task, setTask] = useState<Task | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    if (!taskId) return;
    api
      .get<Task>(`/api/tasks/${taskId}`)
      .then((row) => {
        setTask(row);
        setError(null);
      })
      .catch((e) => setError(errorMessage(e)));
  }, [taskId]);
  useEffect(() => {
    setTask(null);
    setError(null);
    load();
  }, [load]);
  const reloadTask = useDebounced(load, 250);
  useLiveEvent((e) => e.task_id === taskId && reloadTask(), ["task.updated", "tool.call"]);

  return (
    <Drawer
      open={taskId !== null}
      onClose={onClose}
      title={t(task ? task.title : "Task")}
      subtitle={
        task && (
          <span className="flex flex-wrap items-center gap-2">
            <AgentChip agent={task.agent_key} />
            <StatusPill status={task.status} />
            {task.origin === "agent_request" ? <span>{t(`Requested by the ${agentLabel(task.requested_by)} agent`)}</span> : <span>{t("Assigned by the CEO agent")}</span>}
          </span>
        )
      }
    >
      {error && <ErrorBox message={error} onRetry={load} />}
      {!task && !error && <Loading />}
      {task && (
        <div className="space-y-6">
          {task.error && <Notice tone="bad" title={t("Task error")}>{task.error}</Notice>}
          <div>
            <KV k={t("Attempt")}>{task.attempt}</KV>
            <KV k={t("Delegation depth")}>{task.depth}</KV>
            <KV k={t("Duration")}>{duration(elapsed(task.started_at, task.finished_at))}</KV>
            <KV k={t("Tokens")}>
              <span className="num">{compact(task.input_tokens)} {t("in /")}{" "}{compact(task.output_tokens)} {t("out")}</span>
            </KV>
            {task.depends_on.length > 0 && <KV k={t("Depends on")}>{task.depends_on.join(", ")}</KV>}
          </div>
          <div>
            <div className="label mb-2">{t("Brief given to the agent")}</div>
            <p className="whitespace-pre-wrap rounded-xl border border-line bg-black/20 p-3 text-[13px] leading-relaxed text-soft" dir="auto">{task.instructions}</p>
          </div>
          {task.result ? (
            <div>
              <div className="label mb-2">{t("Structured report")}</div>
              <ReportView report={task.result} validation={task.validation} />
            </div>
          ) : (
            task.status !== "failed" && <Notice tone="info">{t("No report yet. It appears here when the agent submits it.")}</Notice>
          )}
          <div>
            <div className="label mb-2">{t("Tool calls (")}{task.tool_calls?.length ?? 0})</div>
            <ToolCallList calls={task.tool_calls ?? []} />
          </div>
        </div>
      )}
    </Drawer>
  );
}
