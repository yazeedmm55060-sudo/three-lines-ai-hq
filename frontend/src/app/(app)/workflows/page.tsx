"use client";

import { Coins, Network, Square, Timer, Users } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Markdown } from "@/components/lazy";
import { TaskDrawer, TaskList, ToolCallList, TraceTimeline } from "@/components/workflow";
import { AgentChip, Badge, Button, Card, CardHeader, Empty, ErrorBox, Loading, Notice, PageHeader, StatusPill, Tabs, cx, useToast } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { denied, useUser } from "@/lib/auth";
import { compact, dateTime, duration, elapsed, timeAgo } from "@/lib/format";
import { useDebounced, useLiveEvent, useLiveRefresh, useNow } from "@/lib/live";
import type { Workflow, WorkflowDetail } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { useT } from "@/lib/i18n";

const STATUSES = ["running", "completed", "failed", "cancelled", "timed_out"];

export default function WorkflowsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Workflows />
    </Suspense>
  );
}

function Workflows() {
  const { t } = useT();
  const router = useRouter();
  const params = useSearchParams();
  const id = params.get("id");
  const [status, setStatus] = useState("");
  const list = useApi<Workflow[]>(`/api/workflows?limit=100${status ? `&status=${status}` : ""}`);
  useLiveRefresh(list.reload, ["workflow.started", "workflow.finished"], 300);
  const now = useNow(Boolean(list.data?.some((w) => w.status === "running")));

  useEffect(() => {
    if (!id && list.data && list.data.length > 0) router.replace(`/workflows?id=${list.data[0].id}`);
  }, [id, list.data, router]);

  return (
    <>
      <PageHeader title={t("Workflow Monitor")} description={t("Each request as a LangGraph run: the plan, every step with its duration and tokens, the agents' reports and the tools they called.")} />
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[360px_minmax(0,1fr)]">
        <Card className="h-fit xl:sticky xl:top-20">
          <div className="flex items-center justify-between gap-2 border-b border-line/70 px-4 py-3">
            <h2 className="text-[15px] font-semibold">{t("Runs")}</h2>
            <select className="input h-8 w-auto py-0 text-xs" value={status} onChange={(e) => setStatus(e.target.value)} aria-label={t("Filter by status")}>
              <option value="">{t("All statuses")}</option>
              {STATUSES.map((s) => <option key={s} value={s}>{t(s.replace("_", " "))}</option>)}
            </select>
          </div>
          {list.error && <div className="p-3"><ErrorBox message={list.error} onRetry={list.reload} /></div>}
          {list.loading && !list.data && <Loading />}
          {list.data?.length === 0 && (
            <Empty title={t(status ? "No runs with this status" : "No workflows yet")} body={t(status ? undefined : "A workflow is created each time you send the CEO a request.")} action={status ? undefined : <Link href="/command"><Button size="sm" variant="primary">{t("Open Command Center")}</Button></Link>} />
          )}
          <ul className="max-h-[70vh] overflow-y-auto p-2">
            {list.data?.map((w) => (
              <li key={w.id}>
                <Link
                  href={`/workflows?id=${w.id}`}
                  className={cx("block rounded-xl px-3 py-2.5 transition-colors", w.id === id ? "bg-accent/12 shadow-[inset_0_0_0_1px_rgb(124_140_255/0.35)]" : "hover:bg-white/[0.04]")}
                >
                  <div className="line-clamp-2 text-[13px] text-fg" dir="auto">{w.request}</div>
                  <div className="mt-1.5 flex items-center gap-2 text-[11px] text-muted">
                    <StatusPill status={w.status} />
                    <span className="num">{duration(elapsed(w.started_at, w.finished_at, now))}</span>
                    <span className="ms-auto">{timeAgo(w.created_at, now)}</span>
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        </Card>

        {id ? <WorkflowView key={id} id={id} onChanged={list.reload} /> : <Card><Empty title={t("Select a run")} /></Card>}
      </div>
    </>
  );
}

function WorkflowView({ id, onChanged }: { id: string; onChanged: () => void }) {
  const { t } = useT();
  const user = useUser();
  const toast = useToast();
  const wf = useApi<WorkflowDetail>(`/api/workflows/${id}`);
  const [tab, setTab] = useState<"answer" | "trace" | "tasks" | "tools">("answer");
  const [taskId, setTaskId] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const w = wf.data;
  const live = w?.status === "running" || w?.status === "pending";
  const now = useNow(Boolean(live));

  const reloadRun = useDebounced(wf.reload, 250);
  useLiveEvent(
    (e) => {
      if (e.workflow_id === id) reloadRun();
    },
    ["workflow.started", "workflow.plan", "task.updated", "step.started", "step.finished", "tool.call", "workflow.validated", "workflow.finished"],
  );
  useLiveRefresh(wf.reload, [], 300);
  useEffect(() => {
    if (live) setTab("trace");
  }, [live]);

  async function cancel() {
    setCancelling(true);
    try {
      await api.post(`/api/workflows/${id}/cancel`);
      toast("info", t("Cancellation requested."));
      onChanged();
    } catch (e) {
      toast("bad", errorMessage(e));
    } finally {
      setCancelling(false);
    }
  }

  if (wf.error) return <Card className="p-5"><ErrorBox message={wf.error} onRetry={wf.reload} /></Card>;
  if (!w) return <Card><Loading /></Card>;

  const tokensIn = w.finished_at ? w.input_tokens + w.cache_read_tokens : w.steps.reduce((n, s) => n + s.input_tokens, 0);
  const tokensOut = w.finished_at ? w.output_tokens : w.steps.reduce((n, s) => n + s.output_tokens, 0);
  const agents = [...new Set(w.tasks.map((row) => row.agent_key))];

  return (
    <div className="min-w-0 space-y-5">
      <Card glow={live}>
        <div className="flex flex-wrap items-start justify-between gap-4 p-5">
          <div className="min-w-0 flex-1">
            <div className="label mb-1.5">{t("Request")}</div>
            <p className="whitespace-pre-wrap text-[15px] leading-relaxed text-fg" dir="auto">{w.request}</p>
            <div className="mt-2 text-[11px] text-muted">{t("Started")}{" "}{dateTime(w.started_at ?? w.created_at)} {t("· run")}{" "}<span className="font-mono">{w.id.slice(0, 8)}</span></div>
          </div>
          <div className="flex items-center gap-2">
            <StatusPill status={w.status} />
            <Link href={`/network?workflow=${w.id}`}><Button size="sm" icon={<Network className="size-3.5" />}>{t("Network view")}</Button></Link>
            {live && <Button size="sm" variant="danger" icon={<Square className="size-3" />} loading={cancelling} unavailable={denied(user, "operator")} onClick={() => void cancel()}>{t("Cancel")}</Button>}
          </div>
        </div>
        <div className="grid grid-cols-2 gap-px border-t border-line/70 bg-line/40 md:grid-cols-4">
          <Cell icon={<Timer className="size-3.5" />} label={t("Duration")} value={duration(elapsed(w.started_at, w.finished_at, now))} />
          <Cell icon={<Users className="size-3.5" />} label={t("Agent runs")} value={String(w.tasks.length)} sub={t(agents.length ? `${agents.length} agent${agents.length > 1 ? "s" : ""}` : "CEO only")} />
          <Cell icon={<Coins className="size-3.5" />} label={t("Tokens in")} value={compact(tokensIn)} sub={w.cache_read_tokens ? t(`${compact(w.cache_read_tokens)} from cache`) : undefined} />
          <Cell icon={<Coins className="size-3.5" />} label={t("Tokens out")} value={compact(tokensOut)} />
        </div>
      </Card>

      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "answer", label: t("Answer & plan") },
          { id: "trace", label: t("Execution trace"), count: w.steps.length },
          { id: "tasks", label: t("Tasks"), count: w.tasks.length },
          { id: "tools", label: t("Tool calls"), count: w.tool_calls.length },
        ]}
      />

      {tab === "answer" && (
        <div className="space-y-5">
          {w.error && <Notice tone="bad" title={t(`Run ${w.status.replace("_", " ")}`)}>{w.error}</Notice>}
          <Card>
            <CardHeader title={t("Final answer")} subtitle={t("Written by the CEO agent from the specialists' reports")} />
            <div className="p-5">
              {w.final_response ? <Markdown text={w.final_response} /> : <Empty title={t(live ? "The agents are still working" : "No final answer was produced")} body={t(live ? "Follow the progress in the Execution trace tab." : undefined)} />}
            </div>
          </Card>
          <Card>
            <CardHeader title={t("Plan")} subtitle={t("How the CEO decomposed the request")} />
            <div className="p-5">
              {!w.plan && <Empty title={t(live ? "The CEO is planning…" : "No plan was recorded")} />}
              {w.plan && (
                <div className="space-y-3">
                  {w.plan.reasoning && <p className="text-[13px] leading-relaxed text-soft" dir="auto">{w.plan.reasoning}</p>}
                  {w.plan.direct_response && <Badge tone="info">{t("Answered directly, no specialist needed")}</Badge>}
                  <ol className="space-y-2">
                    {w.plan.subtasks?.map((s) => (
                      <li key={s.key} className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-black/20 px-3 py-2 text-[13px]">
                        <span className="font-mono text-[11px] text-muted">{s.key}</span>
                        <AgentChip agent={s.agent} />
                        <span className="min-w-0 flex-1 truncate text-soft" dir="auto">{t(s.title)}</span>
                        {s.depends_on.length > 0 && <span className="text-[11px] text-muted">{t("after")}{" "}{s.depends_on.join(", ")}</span>}
                      </li>
                    ))}
                  </ol>
                </div>
              )}
            </div>
          </Card>
        </div>
      )}
      {tab === "trace" && <Card className="p-5"><TraceTimeline steps={w.steps} /></Card>}
      {tab === "tasks" && <Card><TaskList tasks={w.tasks} onOpen={(row) => setTaskId(row.id)} emptyText={t(w.plan?.direct_response ? "The CEO answered directly; no tasks were created." : "No tasks in this run.")} /></Card>}
      {tab === "tools" && <Card className="p-5"><ToolCallList calls={w.tool_calls} /></Card>}

      <TaskDrawer taskId={taskId} onClose={() => setTaskId(null)} />
    </div>
  );
}

function Cell({ icon, label, value, sub }: { icon: React.ReactNode; label: string; value: string; sub?: string }) {
  return (
    <div className="bg-panel px-5 py-3.5">
      <div className="label flex items-center gap-1.5">{icon}{label}</div>
      <div className="num mt-1 text-lg font-semibold text-fg">{value}</div>
      {sub && <div className="text-[11px] text-muted">{sub}</div>}
    </div>
  );
}
