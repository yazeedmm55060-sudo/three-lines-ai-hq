"use client";

import { motion } from "framer-motion";
import { MessageSquare, Plus, Send, Square, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Markdown, NetworkGraph } from "@/components/lazy";
import { TaskDrawer, TaskList, usePulses } from "@/components/workflow";
import { AgentAvatar, AgentChip, Badge, Button, Card, CardHeader, Empty, ErrorBox, Loading, Modal, Notice, PageHeader, Spinner, StatusPill, cx, useToast } from "@/components/ui";
import { agentLabel } from "@/lib/agents";
import { api, errorMessage } from "@/lib/api";
import { denied, useUser } from "@/lib/auth";
import { clock, compact, duration, elapsed, timeAgo } from "@/lib/format";
import { activeAgents, edgesFromTasks } from "@/lib/graph";
import { useDebounced, useEventLog, useLiveEvent, useLiveRefresh, useNow } from "@/lib/live";
import type { AgentView, Conversation, ConversationDetail, WorkflowDetail } from "@/lib/types";
import { useApi } from "@/lib/useApi";

export default function CommandPage() {
  return (
    <Suspense fallback={<Loading />}>
      <CommandCenter />
    </Suspense>
  );
}

function CommandCenter() {
  const user = useUser();
  const toast = useToast();
  const router = useRouter();
  const params = useSearchParams();
  const selected = params.get("c");
  const conversations = useApi<Conversation[]>("/api/conversations");
  const agents = useApi<AgentView[]>("/api/agents");
  const detail = useApi<ConversationDetail>(selected ? `/api/conversations/${selected}` : null);
  const [draft, setDraft] = useState(params.get("prompt") ?? "");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [archiving, setArchiving] = useState<Conversation | null>(null);
  const [taskId, setTaskId] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  // The workflow to monitor: the running one, else the most recent one in this conversation.
  const workflowId = useMemo(() => {
    const d = detail.data;
    if (!d) return null;
    if (d.active_workflow) return d.active_workflow.id;
    for (let i = d.messages.length - 1; i >= 0; i--) if (d.messages[i].workflow_id) return d.messages[i].workflow_id;
    return null;
  }, [detail.data]);
  const workflow = useApi<WorkflowDetail>(workflowId ? `/api/workflows/${workflowId}` : null);
  const busy = Boolean(detail.data?.active_workflow) || workflow.data?.status === "running" || workflow.data?.status === "pending";

  const reloadWorkflow = useDebounced(workflow.reload, 250);
  useLiveEvent(
    (e) => {
      if (e.workflow_id && e.workflow_id === workflowId) reloadWorkflow();
      if (e.type === "workflow.finished" || e.type === "workflow.started") {
        detail.reload();
        conversations.reload();
      }
    },
    ["workflow.started", "workflow.finished", "workflow.plan", "task.updated", "step.finished", "workflow.validated"],
  );
  useLiveRefresh(() => {
    detail.reload();
    workflow.reload();
  }, [], 300); // re-sync after a reconnect

  // Open the newest conversation when none is selected, unless a workspace sent a draft:
  // that request starts its own conversation so it does not mix with an unrelated one.
  const fromWorkspace = params.get("prompt") !== null;
  useEffect(() => {
    if (!selected && !fromWorkspace && conversations.data && conversations.data.length > 0) {
      router.replace(`/command?c=${conversations.data[0].id}`);
    }
  }, [selected, fromWorkspace, conversations.data, router]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [detail.data?.messages.length, busy]);

  const ceo = agents.data?.find((a) => a.key === "ceo");
  const blocked =
    denied(user, "operator") ??
    (ceo && !ceo.effective.provider_configured
      ? `No ${ceo.effective.provider} API key is configured. Add it to ai-hq/.env and restart the backend.`
      : undefined) ??
    (busy ? "A request is already running in this conversation. Wait for it or cancel it." : undefined);

  async function send() {
    const content = draft.trim();
    if (!content || sending) return;
    setSending(true);
    setError(null);
    try {
      let id = selected;
      if (!id) {
        const conv = await api.post<Conversation>("/api/conversations", { title: "New conversation" });
        id = conv.id;
      }
      await api.post(`/api/conversations/${id}/messages`, { content });
      setDraft("");
      conversations.reload();
      if (id !== selected) router.replace(`/command?c=${id}`);
      else detail.reload();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSending(false);
    }
  }

  async function newConversation() {
    try {
      const conv = await api.post<Conversation>("/api/conversations", { title: "New conversation" });
      conversations.reload();
      router.replace(`/command?c=${conv.id}`);
    } catch (e) {
      toast("bad", errorMessage(e));
    }
  }

  async function archive() {
    if (!archiving) return;
    try {
      await api.del(`/api/conversations/${archiving.id}`);
      toast("ok", "Conversation archived.");
      const wasSelected = archiving.id === selected;
      setArchiving(null);
      conversations.reload();
      if (wasSelected) router.replace("/command");
    } catch (e) {
      toast("bad", errorMessage(e));
    }
  }

  async function cancel() {
    if (!workflowId) return;
    try {
      await api.post(`/api/workflows/${workflowId}/cancel`);
      toast("info", "Cancellation requested.");
    } catch (e) {
      toast("bad", errorMessage(e));
    }
  }

  return (
    <>
      <PageHeader
        title="Command Center"
        description="Give the CEO agent a task and watch it plan, delegate and consolidate in real time."
        actions={<Button icon={<Plus className="size-4" />} unavailable={denied(user, "operator")} onClick={() => void newConversation()}>New conversation</Button>}
      />

      <div className="grid gap-5 xl:grid-cols-[250px_minmax(0,1fr)_400px]">
        {/* Conversations */}
        <Card className="h-fit xl:sticky xl:top-20">
          <CardHeader title="Conversations" />
          {conversations.error && <div className="p-3"><ErrorBox message={conversations.error} onRetry={conversations.reload} /></div>}
          {conversations.data?.length === 0 && <Empty icon={<MessageSquare className="size-5" />} title="No conversations yet" body="Write your first request on the right." />}
          <ul className="max-h-[60vh] overflow-y-auto p-2">
            {conversations.data?.map((c) => (
              <li key={c.id} className="group flex items-center">
                <Link
                  href={`/command?c=${c.id}`}
                  className={cx(
                    "min-w-0 flex-1 rounded-lg px-3 py-2 text-[13px] transition-colors",
                    c.id === selected ? "bg-accent/12 text-fg" : "text-muted hover:bg-white/[0.04] hover:text-soft",
                  )}
                >
                  <div className="truncate" dir="auto">{c.title}</div>
                  <div className="text-[10.5px] text-muted">{timeAgo(c.updated_at)}</div>
                </Link>
                <button
                  className="ml-1 rounded-md p-1.5 text-muted opacity-0 hover:bg-white/5 hover:text-bad focus:opacity-100 group-hover:opacity-100 disabled:hidden"
                  aria-label="Archive conversation"
                  title="Archive conversation"
                  disabled={Boolean(denied(user, "operator"))}
                  onClick={() => setArchiving(c)}
                >
                  <Trash2 className="size-3.5" />
                </button>
              </li>
            ))}
          </ul>
        </Card>

        {/* Thread */}
        <Card className="flex min-h-[560px] flex-col">
          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-5" style={{ maxHeight: "calc(100vh - 330px)" }}>
            {detail.error && <ErrorBox message={detail.error} onRetry={detail.reload} />}
            {selected && detail.loading && !detail.data && <Loading />}
            {(!selected || detail.data?.messages.length === 0) && !detail.loading && (
              <Empty
                icon={<AgentAvatar agent="ceo" size={44} />}
                title="Brief the CEO agent"
                body="Describe what you need. The CEO decides which of the Finance, HR, Legal, Documents and Operations agents work on it, then returns one answer that separates verified facts from assumptions."
              />
            )}
            {detail.data?.messages.map((m) =>
              m.role === "user" ? (
                <div key={m.id} className="flex justify-end">
                  <div className="max-w-[85%] rounded-2xl rounded-br-md border border-accent/30 bg-accent/12 px-4 py-2.5">
                    <p className="whitespace-pre-wrap text-[14px] leading-relaxed text-fg" dir="auto">{m.content}</p>
                    <div className="mt-1 text-right text-[10.5px] text-muted">{m.sender} · {clock(m.created_at)}</div>
                  </div>
                </div>
              ) : m.meta?.error ? (
                <Notice key={m.id} tone="bad" title="The request did not complete">{m.content}</Notice>
              ) : (
                <motion.div key={m.id} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="flex gap-3">
                  <AgentAvatar agent="ceo" size={34} />
                  <div className="min-w-0 flex-1 rounded-2xl rounded-tl-md border border-line bg-black/20 px-4 py-3">
                    <Markdown text={m.content} />
                    <div className="mt-2 flex flex-wrap items-center gap-x-3 text-[10.5px] text-muted">
                      <span>CEO agent · {clock(m.created_at)}</span>
                      {m.workflow_id && <Link className="text-accent hover:underline" href={`/workflows?id=${m.workflow_id}`}>Open execution trace</Link>}
                    </div>
                  </div>
                </motion.div>
              ),
            )}
            {busy && (
              <div className="flex items-center gap-3 text-[13px] text-cyan">
                <AgentAvatar agent="ceo" size={34} active />
                <Spinner className="text-cyan" /> The agents are working. Progress is shown on the right.
              </div>
            )}
            <div ref={bottom} />
          </div>

          <div className="border-t border-line p-4">
            {error && <div className="mb-3"><Notice tone="bad">{error}</Notice></div>}
            <div className="flex items-end gap-3">
              <textarea
                className="input max-h-48 min-h-[52px] flex-1 resize-y"
                rows={2}
                dir="auto"
                maxLength={20000}
                placeholder="Describe the task for the CEO agent…  (Ctrl+Enter to send)"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !blocked) void send();
                }}
              />
              <Button variant="primary" icon={<Send className="size-4" />} loading={sending} disabled={!draft.trim()} unavailable={blocked} onClick={() => void send()}>
                Send
              </Button>
            </div>
            {blocked && <p className="mt-2 text-[11px] text-warn">{blocked}</p>}
          </div>
        </Card>

        {/* Live delegation */}
        <DelegationPanel
          workflow={workflow.data}
          loading={workflow.loading}
          agents={agents.data ?? []}
          onCancel={() => void cancel()}
          canCancel={!denied(user, "operator")}
          onOpenTask={setTaskId}
        />
      </div>

      <TaskDrawer taskId={taskId} onClose={() => setTaskId(null)} />
      <Modal
        open={archiving !== null}
        onClose={() => setArchiving(null)}
        title="Archive this conversation?"
        footer={
          <>
            <Button onClick={() => setArchiving(null)}>Keep it</Button>
            <Button variant="danger" onClick={() => void archive()}>Archive</Button>
          </>
        }
      >
        <p className="text-sm text-soft">“{archiving?.title}” disappears from this list. Its workflows and reports stay in the Workflow Monitor.</p>
      </Modal>
    </>
  );
}

function DelegationPanel({
  workflow,
  loading,
  agents,
  onCancel,
  canCancel,
  onOpenTask,
}: {
  workflow: WorkflowDetail | null;
  loading: boolean;
  agents: AgentView[];
  onCancel: () => void;
  canCancel: boolean;
  onOpenTask: (id: string) => void;
}) {
  const live = workflow?.status === "running" || workflow?.status === "pending";
  const now = useNow(Boolean(live));
  const pulses = usePulses(workflow?.id);
  const feed = useEventLog((e) => Boolean(workflow) && e.workflow_id === workflow!.id && (e.type === "agent.message" || e.type === "tool.call"), 40);
  const edges = useMemo(() => edgesFromTasks(workflow?.tasks ?? []), [workflow?.tasks]);
  const active = useMemo(() => {
    const s = activeAgents(workflow?.tasks ?? []);
    const step = workflow?.steps.find((x) => x.status === "running" && x.agent_key === "ceo");
    if (step) s.add("ceo");
    return s;
  }, [workflow]);

  return (
    <div className="space-y-5 xl:sticky xl:top-20 xl:h-fit">
      <Card glow={live}>
        <CardHeader
          title="Live delegation"
          subtitle={workflow ? `Started ${timeAgo(workflow.started_at ?? workflow.created_at, now)}` : "Nothing running"}
          action={
            workflow && (
              <div className="flex items-center gap-2">
                <StatusPill status={workflow.status} />
                {live && (
                  <Button size="sm" variant="danger" icon={<Square className="size-3" />} unavailable={canCancel ? undefined : "Needs the operator role."} onClick={onCancel}>
                    Cancel
                  </Button>
                )}
              </div>
            )
          }
        />
        {!workflow && !loading && <Empty title="No request in this conversation yet" body="When you send a task, the plan, the agents involved and every hand-off appear here as they happen." />}
        {!workflow && loading && <Loading className="py-8" />}
        {workflow && (
          <>
            <div className="grid grid-cols-3 gap-2 border-b border-line/70 px-5 py-3 text-center">
              <Metric label="Elapsed" value={duration(elapsed(workflow.started_at, workflow.finished_at, now))} />
              <Metric label="Agent runs" value={String(workflow.tasks.length)} />
              <Metric label="Tokens" value={compact(workflow.steps.reduce((n, s) => n + s.input_tokens + s.output_tokens, 0))} />
            </div>
            <NetworkGraph edges={edges} agents={agents} active={active} pulses={pulses} showUser height={300} />
            {workflow.plan?.reasoning && (
              <div className="border-t border-line/70 px-5 py-3">
                <div className="label mb-1">CEO plan</div>
                <p className="text-[12.5px] leading-relaxed text-soft" dir="auto">{workflow.plan.reasoning}</p>
              </div>
            )}
            {workflow.error && <div className="px-5 pb-3"><Notice tone="bad">{workflow.error}</Notice></div>}
          </>
        )}
      </Card>

      {workflow && (
        <Card>
          <CardHeader title="Tasks" subtitle={workflow.tasks.length ? "Click a task for its report and tool calls" : undefined} />
          <TaskList
            tasks={workflow.tasks}
            onOpen={(t) => onOpenTask(t.id)}
            emptyText={workflow.plan?.direct_response ? "The CEO answered directly; no specialist was needed." : live ? "The CEO is planning…" : "No tasks were created."}
          />
        </Card>
      )}

      {workflow && (
        <Card>
          <CardHeader title="Hand-offs and tool calls" subtitle="Live events from this run" />
          {feed.length === 0 ? (
            <Empty title={live ? "Waiting for the first event…" : "No live events in memory for this run"} body={live ? undefined : "Live events are kept only while the backend runs. The stored trace is in the Workflow Monitor."} />
          ) : (
            <ul className="max-h-72 space-y-2 overflow-y-auto p-4">
              {feed.map((e) => (
                <li key={e.seq} className="text-[12px]">
                  {e.type === "agent.message" ? (
                    <div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <AgentChip agent={e.sender ?? ""} />
                        <span className="text-muted">→</span>
                        <AgentChip agent={e.recipient ?? ""} />
                        <Badge>{e.kind}</Badge>
                        <span className="ml-auto text-[10.5px] text-muted">{clock(e.ts)}</span>
                      </div>
                      <p className="mt-1 line-clamp-2 text-muted" dir="auto">{e.text}</p>
                    </div>
                  ) : (
                    <div className="flex flex-wrap items-center gap-1.5">
                      <AgentChip agent={e.agent ?? ""} />
                      <span className="text-muted">called</span>
                      <span className="font-mono text-soft">{e.tool}</span>
                      {e.is_error && <Badge tone="bad">error</Badge>}
                      <span className="ml-auto text-[10.5px] text-muted">{clock(e.ts)}</span>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
      {workflow && !live && workflow.tasks.some((t) => (t.validation?.approvals.length ?? 0) > 0) && (
        <Notice tone="warn" title="Actions are waiting for approval" action={<Link href="/approvals"><Button size="sm">Review</Button></Link>}>
          {agentLabel("ceo")} reported proposals that need a human decision. Nothing has been executed.
        </Notice>
      )}
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="num text-[15px] font-semibold text-fg">{value}</div>
      <div className="text-[10.5px] uppercase tracking-wider text-muted">{label}</div>
    </div>
  );
}
