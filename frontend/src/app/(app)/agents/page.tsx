"use client";

import { motion } from "framer-motion";
import { Clock, Coins, Cpu, History, Lock, Wrench } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { TASK_EVENTS, TaskDrawer, TaskList, ToolCallList, useRunningTasks } from "@/components/workflow";
import { AgentAvatar, Badge, Bar, Button, Card, Drawer, Empty, ErrorBox, Field, KV, Loading, Notice, PageHeader, StatusPill, Tabs, useToast } from "@/components/ui";
import { agentColor } from "@/lib/agents";
import { api, errorMessage } from "@/lib/api";
import { denied, useUser } from "@/lib/auth";
import { compact, duration, elapsed, percent, timeAgo } from "@/lib/format";
import { useLiveRefresh, useNow } from "@/lib/live";
import type { AgentOptions, AgentView, Task, ToolCall } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { useT } from "@/lib/i18n";

type AgentStatus = { label: string; tone: "ok" | "info" | "warn" | "muted"; hint: string };

function agentStatus(a: AgentView, running: Task | undefined): AgentStatus {
  if (!a.enabled) return { label: "Disabled", tone: "muted", hint: "An administrator switched this agent off." };
  if (running) return { label: "Working", tone: "info", hint: "A task is running right now." };
  if (!a.effective.provider_configured)
    return { label: "No provider key", tone: "warn", hint: `The ${a.effective.provider} API key is missing in ai-hq/.env, so this agent cannot run.` };
  return { label: "Idle", tone: "ok", hint: "Ready. No task is running." };
}

export default function AgentsPage() {
  const { t } = useT();
  const agents = useApi<AgentView[]>("/api/agents");
  const recent = useApi<Task[]>("/api/tasks?limit=150");
  const { byAgent } = useRunningTasks();
  const [openKey, setOpenKey] = useState<string | null>(null);
  const now = useNow(Object.keys(byAgent).length > 0);

  useLiveRefresh(() => {
    agents.reload();
    recent.reload();
  }, TASK_EVENTS, 500);

  const history = useMemo(() => {
    const map: Record<string, Task[]> = {};
    for (const t of recent.data ?? []) (map[t.agent_key] ??= []).push(t);
    return map;
  }, [recent.data]);

  const working = Object.keys(byAgent).length;

  return (
    <>
      <PageHeader
        title={t("Agent Headquarters")}
        description={t("The six agents, what each one is doing right now, the model it runs on and what it has done so far.")}
        actions={
          <Badge tone={working > 0 ? "info" : "muted"}>
            {t(working > 0 ? `${working} working now` : "All agents idle")}
          </Badge>
        }
      />
      {agents.error && <ErrorBox message={agents.error} onRetry={agents.reload} />}
      {!agents.data && agents.loading && <Loading />}

      <div className="grid grid-cols-1 gap-5 md:grid-cols-2 2xl:grid-cols-3">
        {agents.data?.map((a, i) => {
          const running = byAgent[a.key];
          const st = agentStatus(a, running);
          const color = agentColor(a.key);
          const done = a.stats.tasks_by_status.completed ?? 0;
          const failed = a.stats.tasks_by_status.failed ?? 0;
          const past = (history[a.key] ?? []).filter((row) => row.status !== "running").slice(0, 3);
          return (
            <motion.div key={a.key} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.04, duration: 0.25 }}>
              <Card className="flex h-full flex-col overflow-hidden">
                <div className="h-[3px]" style={{ background: `linear-gradient(90deg, ${color}, transparent)` }} />
                <div className="flex items-start gap-3 p-5 pb-3">
                  <AgentAvatar agent={a.key} size={44} active={Boolean(running)} />
                  <div className="min-w-0 flex-1">
                    <h2 className="truncate text-[15px] font-semibold text-fg">{t(a.name)}</h2>
                    <p className="truncate text-xs text-muted">{t(a.title)}</p>
                  </div>
                  <Badge tone={st.tone} title={st.hint}>{t(st.label)}</Badge>
                </div>

                <div className="mx-5 rounded-xl border border-line bg-black/20 px-3 py-2.5">
                  <div className="label mb-1">{t("Current task")}</div>
                  {running ? (
                    <div>
                      <div className="truncate text-[13px] text-fg" dir="auto">{t(running.title)}</div>
                      <div className="num mt-0.5 flex items-center gap-1 text-[11px] text-cyan">
                        <Clock className="size-3" /> {t("running for")}{" "}{duration(elapsed(running.started_at, null, now))}
                        {t(running.attempt > 1 && ` · attempt ${running.attempt}`)}
                      </div>
                    </div>
                  ) : (
                    <div className="text-[13px] text-muted">{t("No task running")}</div>
                  )}
                </div>

                <div className="grid grid-cols-2 gap-x-4 px-5 pt-3 text-[12.5px]">
                  <div>
                    <div className="label mb-0.5 flex items-center gap-1"><Cpu className="size-3" /> {t("Model")}</div>
                    <div className="truncate font-mono text-[12px] text-soft" title={t(`${a.effective.provider} · effort ${a.effective.effort}`)}>{a.effective.model}</div>
                    <div className="text-[11px] text-muted">{t(a.effective.provider)} {t("· effort")}{" "}{t(a.effective.effort)}</div>
                  </div>
                  <div>
                    <div className="label mb-0.5 flex items-center gap-1"><Coins className="size-3" /> {t("Tokens used")}</div>
                    <div className="num text-[15px] font-semibold text-fg">{compact(a.stats.tokens)}</div>
                    <div className="text-[11px] text-muted">{t(a.key === "ceo" ? "Counted on the workflow (see Workflow Monitor)" : `${a.stats.tasks_total} task run${a.stats.tasks_total === 1 ? "" : "s"}`)}</div>
                  </div>
                </div>

                <div className="px-5 pt-3">
                  <div className="mb-1 flex justify-between text-[11px] text-muted">
                    <span>{done} {t("completed ·")}{" "}{failed} {t("failed")}</span>
                    <span className="num">{t(done + failed ? `${percent(done, done + failed)}% success` : "no finished tasks")}</span>
                  </div>
                  <Bar value={done} max={Math.max(1, done + failed)} color={color} />
                </div>

                <div className="flex-1 px-5 pt-3">
                  <div className="label mb-1.5 flex items-center gap-1"><History className="size-3" /> {t("Execution history")}</div>
                  {a.key === "ceo" ? (
                    <p className="text-[12px] text-muted">{t("The CEO plans and consolidates every request. Its runs are listed per workflow.")}</p>
                  ) : past.length === 0 ? (
                    <p className="text-[12px] text-muted">{t("No runs yet.")}</p>
                  ) : (
                    <ul className="space-y-1">
                      {past.map((row) => (
                        <li key={row.id} className="flex items-center gap-2 text-[12px]">
                          <StatusPill status={row.status} />
                          <span className="min-w-0 flex-1 truncate text-soft" dir="auto">{t(row.title)}</span>
                          <span className="shrink-0 text-muted">{timeAgo(row.finished_at ?? row.created_at)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="mt-4 flex items-center justify-between gap-2 border-t border-line/70 px-5 py-3">
                  <span className="flex items-center gap-1 text-[11px] text-muted"><Wrench className="size-3" /> {a.tools.length} {t("tools")}</span>
                  {a.key === "ceo" ? (
                    <Link href="/workflows"><Button size="sm" variant="ghost">{t("Workflows")}</Button></Link>
                  ) : (
                    <Link href={`/tasks?agent=${a.key}`}><Button size="sm" variant="ghost">{t("All tasks")}</Button></Link>
                  )}
                  <Button size="sm" onClick={() => setOpenKey(a.key)}>{t("Details & settings")}</Button>
                </div>
              </Card>
            </motion.div>
          );
        })}
      </div>

      <AgentDrawer agentKey={openKey} onClose={() => setOpenKey(null)} onChanged={agents.reload} />
    </>
  );
}

function AgentDrawer({ agentKey, onClose, onChanged }: { agentKey: string | null; onClose: () => void; onChanged: () => void }) {
  const { t } = useT();
  const user = useUser();
  const toast = useToast();
  const detail = useApi<AgentView>(agentKey ? `/api/agents/${agentKey}` : null);
  const options = useApi<AgentOptions>(agentKey ? "/api/agents/options" : null);
  const activity = useApi<{ tasks: Task[]; tool_calls: ToolCall[] }>(agentKey ? `/api/agents/${agentKey}/activity?limit=40` : null);
  const [tab, setTab] = useState<"overview" | "config" | "history" | "prompt">("overview");
  const [provider, setProvider] = useState("");
  const [model, setModel] = useState("");
  const [effort, setEffort] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [taskId, setTaskId] = useState<string | null>(null);
  const a = detail.data;
  const adminOnly = denied(user, "admin");

  useEffect(() => setTab("overview"), [agentKey]);
  useEffect(() => {
    if (!a) return;
    setProvider(a.configured.provider ?? "");
    setModel(a.configured.model ?? "");
    setEffort(a.configured.effort ?? "");
    setError(null);
  }, [a]);
  useLiveRefresh(activity.reload, ["task.updated"], 600);

  async function patch(body: Record<string, unknown>, okText: string) {
    if (!agentKey) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await api.patch<AgentView>(`/api/agents/${agentKey}`, body);
      detail.setData(updated);
      onChanged();
      toast("ok", okText);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  }

  const effectiveProvider = provider || options.data?.defaults.provider || "anthropic";
  const dirty = a ? provider !== (a.configured.provider ?? "") || model !== (a.configured.model ?? "") || effort !== (a.configured.effort ?? "") : false;

  return (
    <>
      <Drawer open={agentKey !== null} onClose={onClose} title={t(a?.name ?? "Agent")} subtitle={a?.title}>
        {detail.error && <ErrorBox message={detail.error} onRetry={detail.reload} />}
        {!a && detail.loading && <Loading />}
        {a && (
          <div className="space-y-5">
            <Tabs
              value={tab}
              onChange={setTab}
              tabs={[
                { id: "overview", label: t("Overview") },
                { id: "config", label: t("Model & status") },
                { id: "history", label: t("History"), count: activity.data?.tasks.length },
                { id: "prompt", label: t("Prompt & schema") },
              ]}
            />

            {tab === "overview" && (
              <div className="space-y-5">
                <p className="text-[13px] leading-relaxed text-soft">{t(a.description)}</p>
                <div>
                  <KV k={t("Running on")}>{a.effective.provider} · <span className="font-mono">{a.effective.model}</span></KV>
                  <KV k={t("Reasoning effort")}>{t(a.effective.effort)}</KV>
                  <KV k={t("Can consult other agents")}>{t(a.can_delegate ? "Yes, within the depth limit" : "No")}</KV>
                  <KV k={t("May read from Odoo")}>{a.odoo_read.length ? a.odoo_read.join(", ") : "nothing"}</KV>
                  <KV k={t("May propose Odoo changes to")}>{a.odoo_write.length ? a.odoo_write.join(", ") : "nothing"}</KV>
                </div>
                <div>
                  <div className="label mb-2">{t("Tools (")}{a.tools.length})</div>
                  {a.tools.length === 0 && <p className="text-[13px] text-muted">{t("The CEO has no data tools. It plans with")}{" "}<span className="font-mono">{t("submit_plan")}</span> {t("and writes the final answer.")}</p>}
                  <ul className="space-y-2">
                    {a.tools.map((row) => (
                      <li key={row.name} className="rounded-xl border border-line bg-black/20 p-3">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-[12.5px] text-fg">{t(row.name)}</span>
                          {row.sensitive && <Badge tone="warn" title={t("This tool only queues a request for human approval; it never executes a change.")}><Lock className="size-3" /> {t("approval-gated")}</Badge>}
                        </div>
                        <p className="mt-1 text-[12px] leading-relaxed text-muted">{t(row.description)}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            )}

            {tab === "config" && (
              <div className="space-y-4">
                {adminOnly && <Notice tone="info">{t("Only an administrator can change agent configuration. You can view it.")}</Notice>}
                {!a.effective.provider_configured && (
                  <Notice tone="warn" title={t("Provider key missing")}>
                    {t("The")}{" "}{a.effective.provider} {t("provider has no API key in")}{" "}<span className="font-mono">{t("ai-hq/.env")}</span>{t(". The agent cannot run until it is added.")}
                  </Notice>
                )}
                <div className="flex items-center justify-between rounded-xl border border-line bg-black/20 px-4 py-3">
                  <div>
                    <div className="text-[13px] font-medium text-fg">{t(a.enabled ? "Agent enabled" : "Agent disabled")}</div>
                    <div className="text-[11px] text-muted">{t(a.key === "ceo" ? "The CEO receives every request and cannot be disabled." : "A disabled agent is left out of the CEO's roster.")}</div>
                  </div>
                  <Button
                    size="sm"
                    variant={a.enabled ? "danger" : "primary"}
                    loading={saving}
                    unavailable={t(adminOnly ?? (a.key === "ceo" ? "The CEO agent cannot be disabled." : undefined))}
                    onClick={() => void patch({ enabled: !a.enabled }, a.enabled ? "Agent disabled." : "Agent enabled.")}
                  >
                    {t(a.enabled ? "Disable" : "Enable")}
                  </Button>
                </div>
                <Field label={t("Provider")} hint={t(`Empty = system default (${options.data?.defaults.provider ?? "…"}).`)}>
                  <select className="input" value={provider} disabled={Boolean(adminOnly)} onChange={(e) => { setProvider(e.target.value); setModel(""); }}>
                    <option value="">{t("System default")}</option>
                    {options.data?.providers.map((p) => <option key={p} value={p}>{p}</option>)}
                  </select>
                </Field>
                <Field
                  label={t("Model")}
                  hint={t(effectiveProvider === "anthropic" ? `Empty = ${options.data?.defaults.anthropic_model ?? "default"}.` : `Empty = ${options.data?.defaults.openai_model ?? "default"}. Type any model id your OpenAI key can use.`)}
                >
                  {effectiveProvider === "anthropic" ? (
                    <select className="input" value={model} disabled={Boolean(adminOnly)} onChange={(e) => setModel(e.target.value)}>
                      <option value="">{t("Provider default")}</option>
                      {options.data?.anthropic_models.map((m) => <option key={m} value={m}>{m}</option>)}
                    </select>
                  ) : (
                    <input className="input font-mono" value={model} disabled={Boolean(adminOnly)} maxLength={64} placeholder={t("Provider default")} onChange={(e) => setModel(e.target.value.trim())} />
                  )}
                </Field>
                <Field label={t("Reasoning effort")} hint={t(`Empty = system default (${options.data?.defaults.effort ?? "…"}).`)}>
                  <select className="input" value={effort} disabled={Boolean(adminOnly)} onChange={(e) => setEffort(e.target.value)}>
                    <option value="">{t("System default")}</option>
                    {options.data?.efforts.map((x) => <option key={x} value={x}>{t(x)}</option>)}
                  </select>
                </Field>
                {error && <Notice tone="bad">{error}</Notice>}
                <div className="flex justify-end gap-2">
                  <Button unavailable={adminOnly} loading={saving} onClick={() => void patch({ reset: true }, "Reset to system defaults.")}>{t("Reset to defaults")}</Button>
                  <Button
                    variant="primary"
                    loading={saving}
                    disabled={!dirty}
                    unavailable={adminOnly}
                    onClick={() => void patch({ provider: provider || null, model: model || null, effort: effort || null }, "Agent configuration saved.")}
                  >
                    {t("Save")}
                  </Button>
                </div>
              </div>
            )}

            {tab === "history" && (
              <div className="space-y-5">
                {activity.error && <ErrorBox message={activity.error} onRetry={activity.reload} />}
                {activity.loading && !activity.data && <Loading />}
                {activity.data && (
                  <>
                    <div>
                      <div className="label mb-2">{t("Recent task runs")}</div>
                      <div className="-mx-6 border-y border-line/60">
                        <TaskList tasks={activity.data.tasks} onOpen={(row) => setTaskId(row.id)} emptyText={t(a.key === "ceo" ? "The CEO has no task rows; see the Workflow Monitor." : "This agent has not run a task yet.")} />
                      </div>
                    </div>
                    <div>
                      <div className="label mb-2">{t("Recent tool calls")}</div>
                      <ToolCallList calls={activity.data.tool_calls} />
                    </div>
                  </>
                )}
              </div>
            )}

            {tab === "prompt" && (
              <div className="space-y-4">
                {Object.entries(a.system_prompt ?? {}).map(([name, text]) => (
                  <div key={name}>
                    <div className="label mb-2">{t(`${name.replace(/_/g, " ")} prompt`)}</div>
                    <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded-xl border border-line bg-black/30 p-3 font-mono text-[11.5px] leading-relaxed text-soft">{text}</pre>
                  </div>
                ))}
                <div>
                  <div className="label mb-2">{t("Structured output fields")}</div>
                  {a.output_schema?.properties ? (
                    <div className="flex flex-wrap gap-1.5">
                      {Object.keys(a.output_schema.properties).map((f) => <Badge key={f}>{f}</Badge>)}
                    </div>
                  ) : (
                    <Empty title={t("No schema")} />
                  )}
                </div>
                <Notice tone="info">{t("Prompts and schemas live in code (")}<span className="font-mono">{t("backend/app/agents/")}{a.key}{t(".py")}</span>{t(") and are shown read-only here.")}</Notice>
              </div>
            )}
          </div>
        )}
      </Drawer>
      <TaskDrawer taskId={taskId} onClose={() => setTaskId(null)} />
    </>
  );
}
