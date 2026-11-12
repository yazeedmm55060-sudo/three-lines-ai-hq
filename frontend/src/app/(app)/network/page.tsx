"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { NetworkGraph } from "@/components/lazy";
import { TASK_EVENTS, TaskDrawer, usePulses, useRunningTasks } from "@/components/workflow";
import { AgentAvatar, AgentChip, Badge, Button, Card, CardHeader, Empty, ErrorBox, Loading, PageHeader, StatusPill } from "@/components/ui";
import { clock, compact, timeAgo } from "@/lib/format";
import { activeAgents, edgesFromNetwork, edgesFromTasks } from "@/lib/graph";
import { useEventLog, useLive, useLiveRefresh } from "@/lib/live";
import type { AgentView, NetworkEdge, Workflow, WorkflowDetail } from "@/lib/types";
import { useApi } from "@/lib/useApi";

export default function NetworkPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Network />
    </Suspense>
  );
}

function Network() {
  const router = useRouter();
  const params = useSearchParams();
  const scope = params.get("workflow") ?? "all";
  const { status } = useLive();
  const agents = useApi<AgentView[]>("/api/agents");
  const workflows = useApi<Workflow[]>("/api/workflows?limit=40");
  const network = useApi<{ edges: NetworkEdge[] }>("/api/network");
  const detail = useApi<WorkflowDetail>(scope !== "all" ? `/api/workflows/${scope}` : null);
  const running = useRunningTasks();
  const pulses = usePulses(scope === "all" ? null : scope);
  const [selected, setSelected] = useState<string | null>(null);
  const [taskId, setTaskId] = useState<string | null>(null);
  const [followed, setFollowed] = useState(false);

  useLiveRefresh(() => {
    network.reload();
    workflows.reload();
    if (scope !== "all") detail.reload();
  }, [...TASK_EVENTS, "agent.message"], 400);

  // Follow a running workflow once, so opening the page during a run shows it straight away.
  const live = workflows.data?.find((w) => w.status === "running" || w.status === "pending");
  useEffect(() => {
    if (!followed && live && scope === "all" && !params.get("workflow")) {
      setFollowed(true);
      router.replace(`/network?workflow=${live.id}`);
    }
  }, [live, scope, followed, params, router]);

  const messages = useEventLog((e) => e.type === "agent.message" && (scope === "all" || e.workflow_id === scope), 50);

  const edges = useMemo(
    () => (scope === "all" ? edgesFromNetwork(network.data?.edges ?? []) : edgesFromTasks(detail.data?.tasks ?? [])),
    [scope, network.data, detail.data],
  );
  const active = useMemo(() => {
    if (scope === "all") return new Set(running.all.map((t) => t.agent_key));
    const s = activeAgents(detail.data?.tasks ?? []);
    if (detail.data?.steps.some((x) => x.status === "running" && x.agent_key === "ceo")) s.add("ceo");
    return s;
  }, [scope, running.all, detail.data]);
  const showUser = scope === "all" ? (workflows.data?.length ?? 0) > 0 : Boolean(detail.data);

  const selectedAgent = agents.data?.find((a) => a.key === selected);
  const selectedEdges = edges.filter((e) => e.source === selected || e.target === selected);
  const error = agents.error ?? network.error ?? (scope !== "all" ? detail.error : null);

  return (
    <>
      <PageHeader
        title="Agent Communication Network"
        description="Who assigned work to whom and which agents consulted each other. Edges are built from stored tasks; they light up when a live message passes."
        actions={
          <>
            <Badge tone={status === "open" ? "ok" : "muted"}>{status === "open" ? "Live stream connected" : "Live stream offline"}</Badge>
            <select
              className="input h-10 w-[320px] max-w-full"
              aria-label="Scope"
              value={scope}
              onChange={(e) => router.replace(e.target.value === "all" ? "/network" : `/network?workflow=${e.target.value}`)}
            >
              <option value="all">All recorded activity</option>
              {workflows.data?.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.status === "running" ? "● " : ""}
                  {w.request.slice(0, 60)} ({w.status.replace("_", " ")})
                </option>
              ))}
            </select>
          </>
        }
      />

      {error && <div className="mb-4"><ErrorBox message={error} onRetry={() => { agents.reload(); network.reload(); detail.reload(); }} /></div>}

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
        <Card className="overflow-hidden">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-1 border-b border-line/70 px-5 py-3 text-[11.5px] text-muted">
            <span className="flex items-center gap-2"><span className="h-0.5 w-6 rounded bg-accent" /> CEO assignment</span>
            <span className="flex items-center gap-2"><span className="h-0.5 w-6 rounded border-t-2 border-dashed border-cyan" /> Agent-to-agent consultation</span>
            <span className="flex items-center gap-2"><span className="live-dot size-2 rounded-full bg-ok" /> Working now</span>
            {scope !== "all" && detail.data && (
              <span className="ml-auto flex items-center gap-2">
                <StatusPill status={detail.data.status} />
                <Link href={`/workflows?id=${scope}`} className="text-accent hover:underline">Open trace</Link>
              </span>
            )}
          </div>
          {agents.data ? (
            <NetworkGraph edges={edges} agents={agents.data} active={active} pulses={pulses} showUser={showUser} selected={selected} onSelect={setSelected} height={580} />
          ) : (
            <Loading />
          )}
        </Card>

        <div className="space-y-5">
          <Card>
            <CardHeader title={selectedAgent ? selectedAgent.name : selected === "user" ? "You" : "Selection"} subtitle={selectedAgent?.title ?? (selected ? undefined : "Click a node to inspect it")} />
            {!selected && <Empty title="Nothing selected" />}
            {selected === "user" && <p className="px-5 py-4 text-[13px] text-muted">Requests enter through the CEO agent. Send one from the Command Center.</p>}
            {selectedAgent && (
              <div className="space-y-3 p-5 text-[13px]">
                <div className="flex items-center gap-3">
                  <AgentAvatar agent={selectedAgent.key} size={40} active={active.has(selectedAgent.key)} />
                  <div>
                    <div className="font-mono text-[12px] text-soft">{selectedAgent.effective.model}</div>
                    <div className="text-[11px] text-muted">{selectedAgent.stats.tasks_total} task runs · {compact(selectedAgent.stats.tokens)} tokens</div>
                  </div>
                </div>
                {running.byAgent[selectedAgent.key] ? (
                  <button className="w-full rounded-xl border border-cyan/30 bg-cyan/5 px-3 py-2 text-left" onClick={() => setTaskId(running.byAgent[selectedAgent.key].id)}>
                    <div className="label mb-0.5 text-cyan">Working on</div>
                    <div className="truncate text-fg" dir="auto">{running.byAgent[selectedAgent.key].title}</div>
                  </button>
                ) : (
                  <p className="text-muted">{selectedAgent.enabled ? "No task running." : "This agent is disabled."}</p>
                )}
                <div>
                  <div className="label mb-1.5">Links in this view</div>
                  {selectedEdges.length === 0 && <p className="text-muted">None.</p>}
                  <ul className="space-y-1.5">
                    {selectedEdges.map((e) => (
                      <li key={e.id} className="flex items-center gap-1.5 text-[12px]">
                        <AgentChip agent={e.source} /> <span className="text-muted">→</span> <AgentChip agent={e.target} />
                        <span className="num ml-auto text-muted">{e.count}×{e.failed ? ` · ${e.failed} failed` : ""}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <Link href={`/agents`}><Button size="sm" className="w-full">Open Agent Headquarters</Button></Link>
              </div>
            )}
          </Card>

          <Card>
            <CardHeader title="Live messages" subtitle="Hand-offs received over the event stream" />
            {messages.length === 0 ? (
              <Empty title="No messages in memory" body="Messages appear here while a request runs. Past communication is in the table below and in each workflow's trace." />
            ) : (
              <ul className="max-h-[360px] space-y-3 overflow-y-auto p-4">
                {messages.map((e) => (
                  <li key={e.seq} className="text-[12px]">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <AgentChip agent={e.sender ?? ""} /> <span className="text-muted">→</span> <AgentChip agent={e.recipient ?? ""} />
                      <Badge>{e.kind}</Badge>
                      <span className="ml-auto text-[10.5px] text-muted">{clock(e.ts)}</span>
                    </div>
                    <p className="mt-1 line-clamp-2 text-muted" dir="auto">{e.text}</p>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>

      <Card className="mt-5">
        <CardHeader
          title={scope === "all" ? "Recorded links" : "Messages in this workflow"}
          subtitle={scope === "all" ? "Aggregated from every stored task" : "One row per assignment or consultation, from stored tasks"}
        />
        {scope === "all" ? (
          edges.length === 0 ? (
            <Empty title="No communication recorded yet" body="Run a request from the Command Center. Nothing is shown here until agents actually exchange work." action={<Link href="/command"><Button variant="primary" size="sm">Open Command Center</Button></Link>} />
          ) : (
            <div className="overflow-x-auto">
              <table className="tbl">
                <thead><tr><th>From</th><th>To</th><th>Type</th><th>Count</th><th>Failed</th></tr></thead>
                <tbody>
                  {edges.map((e) => (
                    <tr key={e.id}>
                      <td><AgentChip agent={e.source} /></td>
                      <td><AgentChip agent={e.target} /></td>
                      <td>{e.kind === "assignment" ? "CEO assignment" : "Consultation"}</td>
                      <td className="num">{e.count}</td>
                      <td className="num">{e.failed || "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        ) : !detail.data ? (
          <Loading />
        ) : detail.data.tasks.length === 0 ? (
          <Empty title={detail.data.plan?.direct_response ? "The CEO answered this request directly" : "No tasks in this workflow"} />
        ) : (
          <div className="overflow-x-auto">
            <table className="tbl">
              <thead><tr><th>From</th><th>To</th><th>Subject</th><th>Status</th><th>When</th></tr></thead>
              <tbody>
                {detail.data.tasks.map((t) => (
                  <tr key={t.id} className="clickable" onClick={() => setTaskId(t.id)}>
                    <td><AgentChip agent={t.requested_by} /></td>
                    <td><AgentChip agent={t.agent_key} /></td>
                    <td className="max-w-[420px] truncate" dir="auto">{t.title}</td>
                    <td><StatusPill status={t.status} /></td>
                    <td className="whitespace-nowrap text-muted">{timeAgo(t.created_at)}</td>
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
