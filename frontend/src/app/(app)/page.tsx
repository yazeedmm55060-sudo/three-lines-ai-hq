"use client";

import { Activity, ArrowRight, Coins, Download, Eye, ListChecks, Send, ShieldCheck, Trash2, Workflow as WorkflowIcon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { AreaTrend, BarSeries, Markdown } from "@/components/lazy";
import { AgentAvatar, Bar, Button, Card, CardHeader, DemoBadge, Empty, ErrorBox, Loading, Modal, Notice, PageHeader, Stat, StatusPill, useToast } from "@/components/ui";
import { agentColor, agentLabel } from "@/lib/agents";
import { api, API_URL, errorMessage } from "@/lib/api";
import { denied, useUser } from "@/lib/auth";
import { compact, dateTime, money, percent, timeAgo } from "@/lib/format";
import { useLiveRefresh } from "@/lib/live";
import type { Conversation, Report } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { useT } from "@/lib/i18n";

interface Dashboard {
  provider_ready: boolean;
  odoo_mode: string;
  workflows: { by_status: Record<string, number>; total: number; running_now: number };
  tasks: { by_status: Record<string, number>; total: number };
  tokens: { input: number; output: number; cache_read: number };
  by_agent: { agent: string; tasks: number; tokens: number }[];
  activity: { day: string; workflows: number; tokens: number }[];
  documents: { by_status: Record<string, number>; total: number };
  pending_approvals: number;
  finance: {
    error?: string;
    receivables_open?: number;
    receivables_overdue?: number;
    payables_open?: number;
    currency?: string;
    monthly?: { month: string; revenue: number; costs: number; margin: number }[];
  };
  recent_workflows: { id: string; request: string; status: string; created_at: string; agent_calls: number }[];
}

interface OpsSummary {
  projects_at_risk: { name: string; manager: string; stage: string; deadline: string; reasons: string[] }[];
  late_purchase_orders: { number: string; vendor: string; days_late: number }[];
  open_purchase_orders: { count: number; value: number };
  project_count: number;
}

const LIVE = ["workflow.started", "workflow.finished", "task.updated", "approval.created", "approval.decided", "document.status"];

export default function DashboardPage() {
  const { t } = useT();
  const user = useUser();
  const router = useRouter();
  const toast = useToast();
  const dash = useApi<Dashboard>("/api/dashboard");
  const ops = useApi<OpsSummary>("/api/operations/summary");
  const reports = useApi<Report[]>("/api/reports");
  const [prompt, setPrompt] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [viewing, setViewing] = useState<Report | null>(null);
  const [deleting, setDeleting] = useState<Report | null>(null);

  useLiveRefresh(() => {
    dash.reload();
    reports.reload();
  }, LIVE, 700);

  async function send() {
    const content = prompt.trim();
    if (!content) return;
    setSending(true);
    setSendError(null);
    try {
      const conv = await api.post<Conversation>("/api/conversations", { title: t("New conversation") });
      await api.post(`/api/conversations/${conv.id}/messages`, { content });
      router.push(`/command?c=${conv.id}`);
    } catch (e) {
      setSendError(errorMessage(e));
      setSending(false);
    }
  }

  async function openReport(r: Report) {
    try {
      setViewing(await api.get<Report>(`/api/reports/${r.id}`));
    } catch (e) {
      toast("bad", errorMessage(e));
    }
  }

  async function removeReport() {
    if (!deleting) return;
    try {
      await api.del(`/api/reports/${deleting.id}`);
      toast("ok", t("Report deleted."));
      setDeleting(null);
      reports.reload();
    } catch (e) {
      toast("bad", errorMessage(e));
    }
  }

  const d = dash.data;
  const writeBlocked = denied(user, "operator");
  const done = d ? (d.tasks.by_status.completed ?? 0) : 0;
  const finished = d ? done + (d.tasks.by_status.failed ?? 0) : 0;
  const maxAgentTasks = Math.max(1, ...(d?.by_agent.map((a) => a.tasks) ?? [1]));

  return (
    <>
      <PageHeader
        title={t("Executive Dashboard")}
        description={t("Live state of the agent organisation and the business data it works on. Every number is read from the backend.")}
      />

      {dash.error && <ErrorBox message={dash.error} onRetry={dash.reload} />}
      {!d && dash.loading && <Loading />}

      {d && (
        <div className="space-y-5">
          {!d.provider_ready && (
            <Notice tone="warn" title={t("Agents cannot run yet")} action={<Link href="/settings"><Button size="sm">{t("Open settings")}</Button></Link>}>
              {t("No AI provider key is configured. Add")}{" "}<code className="font-mono">{t("ANTHROPIC_API_KEY")}</code> {t("or")}{" "}
              <code className="font-mono">{t("OPENAI_API_KEY")}</code> {t("to")}{" "}<code className="font-mono">{t("ai-hq/.env")}</code> {t("and restart the backend. The system never generates placeholder answers, so requests are refused until then.")}
            </Notice>
          )}

          <Card glow className="p-5">
            <div className="mb-3 flex items-center justify-between gap-3">
              <div>
                <h2 className="text-[15px] font-semibold">{t("Brief the CEO agent")}</h2>
                <p className="text-xs text-muted">{t("It plans the work, delegates to the specialists and returns one consolidated answer.")}</p>
              </div>
              <Link href="/command" className="hidden items-center gap-1 text-xs text-accent hover:underline sm:inline-flex">
                {t("Open Command Center")}{" "}<ArrowRight className="size-3.5 rtl:-scale-x-100" />
              </Link>
            </div>
            <div className="flex flex-col gap-3 sm:flex-row">
              <textarea
                className="input min-h-[52px] flex-1 resize-y"
                rows={2}
                dir="auto"
                placeholder={t("e.g. Which overdue receivables put this quarter's cash position at risk, and what do the contracts say about late payment?")}
                value={prompt}
                maxLength={20000}
                onChange={(e) => setPrompt(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) void send();
                }}
              />
              <Button
                variant="primary"
                className="sm:self-end"
                icon={<Send className="size-4" />}
                loading={sending}
                disabled={!prompt.trim()}
                unavailable={t(writeBlocked ?? (!d.provider_ready ? "No AI provider key is configured (see System Settings)." : undefined))}
                onClick={() => void send()}
              >
                {t("Send to CEO")}
              </Button>
            </div>
            {sendError && <div className="mt-3"><Notice tone="bad">{sendError}</Notice></div>}
          </Card>

          <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
            <Stat
              label={t("Workflows")}
              value={compact(d.workflows.total)}
              sub={d.workflows.running_now > 0 ? `${d.workflows.running_now} running now` : `${d.workflows.by_status.completed ?? 0} completed · ${d.workflows.by_status.failed ?? 0} failed`}
              icon={<WorkflowIcon className="size-4" />}
              tone={d.workflows.running_now > 0 ? "info" : "accent"}
            />
            <Stat
              label={t("Task success")}
              value={finished ? `${percent(done, finished)}%` : "–"}
              sub={finished ? `${done} of ${finished} finished tasks completed` : "No tasks have finished yet"}
              icon={<ListChecks className="size-4" />}
              tone="ok"
            />
            <Stat
              label={t("Tokens used")}
              value={compact(d.tokens.input + d.tokens.output + d.tokens.cache_read)}
              sub={`${compact(d.tokens.input)} in · ${compact(d.tokens.output)} out · ${compact(d.tokens.cache_read)} cached`}
              icon={<Coins className="size-4" />}
            />
            <Stat
              label={t("Awaiting approval")}
              value={d.pending_approvals}
              sub={<Link href="/approvals" className="text-accent hover:underline">{t("Open the approval center")}</Link>}
              icon={<ShieldCheck className="size-4" />}
              tone={d.pending_approvals > 0 ? "warn" : "muted"}
            />
          </div>

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
            <Card className="xl:col-span-2">
              <CardHeader title={t("Workflow activity")} subtitle={t("Requests started per day, last 14 days")} action={<Activity className="size-4 text-muted" />} />
              <div className="p-4">
                {d.workflows.total === 0 ? (
                  <Empty title={t("No workflows have run yet")} body={t("Send a request to the CEO agent and the activity appears here.")} />
                ) : (
                  <AreaTrend data={d.activity.map((a) => ({ ...a, day: a.day.slice(5) }))} xKey="day" series={[{ key: "workflows", label: t("Workflows"), color: "#7c8cff" }]} />
                )}
              </div>
            </Card>
            <Card>
              <CardHeader title={t("Agent workload")} subtitle={t("Tasks and tokens per agent, all time")} />
              <div className="space-y-3.5 p-5">
                {d.by_agent.length === 0 && <Empty title={t("No agent has worked yet")} />}
                {[...d.by_agent].sort((a, b) => b.tasks - a.tasks).map((a) => (
                  <div key={a.agent} className="flex items-center gap-3">
                    <AgentAvatar agent={a.agent} size={28} />
                    <div className="min-w-0 flex-1">
                      <div className="mb-1 flex items-baseline justify-between text-[12.5px]">
                        <span className="font-medium text-fg">{t(agentLabel(a.agent))}</span>
                        <span className="num text-muted">{a.tasks} {t("tasks ·")}{" "}{compact(a.tokens)} {t("tok")}</span>
                      </div>
                      <Bar value={a.tasks} max={maxAgentTasks} color={agentColor(a.agent)} />
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
            <Card className="xl:col-span-2">
              <CardHeader
                title={t("Revenue and costs")}
                subtitle={t("Posted invoices and vendor bills by month (Odoo)")}
                action={<div className="flex items-center gap-2">{d.odoo_mode === "mock" && <DemoBadge />}<Link href="/finance" className="text-xs text-accent hover:underline">{t("Details")}</Link></div>}
              />
              <div className="p-4">
                {d.finance.error ? (
                  <Notice tone="bad" title={t("Odoo is not available")}>{d.finance.error}</Notice>
                ) : (
                  <>
                    <div className="mb-3 grid grid-cols-3 gap-3 px-1">
                      <Mini label={t("Open receivables")} value={money(d.finance.receivables_open, d.finance.currency)} />
                      <Mini label={t("Overdue")} value={money(d.finance.receivables_overdue, d.finance.currency)} bad={(d.finance.receivables_overdue ?? 0) > 0} />
                      <Mini label={t("Open payables")} value={money(d.finance.payables_open, d.finance.currency)} />
                    </div>
                    <BarSeries
                      data={d.finance.monthly ?? []}
                      xKey="month"
                      unit={d.finance.currency}
                      series={[
                        { key: "revenue", label: t("Revenue"), color: "#34d399" },
                        { key: "costs", label: t("Costs"), color: "#7c8cff" },
                      ]}
                    />
                  </>
                )}
              </div>
            </Card>
            <Card>
              <CardHeader title={t("Operations watchlist")} subtitle={t("Projects at risk and late purchase orders (Odoo)")} action={d.odoo_mode === "mock" ? <DemoBadge /> : undefined} />
              <div className="p-5">
                {ops.error && <Notice tone="bad">{ops.error}</Notice>}
                {ops.loading && !ops.data && <Loading className="py-6" />}
                {ops.data && ops.data.projects_at_risk.length === 0 && ops.data.late_purchase_orders.length === 0 && <Empty title={t("Nothing at risk")} />}
                <ul className="space-y-2.5">
                  {ops.data?.projects_at_risk.slice(0, 4).map((p) => (
                    <li key={p.name} className="rounded-xl border border-line bg-black/20 px-3 py-2.5">
                      <div className="text-[13px] font-medium text-fg">{t(p.name)}</div>
                      <div className="mt-0.5 text-[11px] text-bad">{p.reasons.map((r) => t(r)).join(" · ")}</div>
                    </li>
                  ))}
                  {ops.data?.late_purchase_orders.slice(0, 3).map((p) => (
                    <li key={p.number} className="flex items-center justify-between rounded-xl border border-line bg-black/20 px-3 py-2.5 text-[12.5px]">
                      <span className="text-soft">{p.number} · {p.vendor}</span>
                      <span className="num whitespace-nowrap text-warn">{t(`${p.days_late}d late`)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
            <Card>
              <CardHeader title={t("Recent requests")} action={<Link href="/workflows" className="text-xs text-accent hover:underline">{t("All workflows")}</Link>} />
              {d.recent_workflows.length === 0 ? (
                <Empty title={t("No requests yet")} />
              ) : (
                <ul className="divide-y divide-line/60">
                  {d.recent_workflows.map((w) => (
                    <li key={w.id}>
                      <Link href={`/workflows?id=${w.id}`} className="flex items-center gap-3 px-5 py-3 hover:bg-white/[0.035]">
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-[13px] text-fg" dir="auto">{w.request}</div>
                          <div className="mt-0.5 text-[11px] text-muted">{timeAgo(w.created_at)} · {w.agent_calls} {t("agent runs")}</div>
                        </div>
                        <StatusPill status={w.status} />
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
            <Card>
              <CardHeader title={t("Reports")} subtitle={t("Saved automatically when a multi-agent request completes")} />
              {reports.error && <div className="p-4"><ErrorBox message={reports.error} onRetry={reports.reload} /></div>}
              {reports.data && reports.data.length === 0 && <Empty title={t("No reports yet")} />}
              <ul className="divide-y divide-line/60">
                {reports.data?.slice(0, 6).map((r) => (
                  <li key={r.id} className="flex items-center gap-2 px-5 py-3">
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[13px] text-fg" dir="auto">{t(r.title)}</div>
                      <div className="mt-0.5 text-[11px] text-muted">{dateTime(r.created_at)}</div>
                    </div>
                    <Button size="sm" variant="ghost" icon={<Eye className="size-3.5" />} onClick={() => void openReport(r)}>{t("View")}</Button>
                    <a href={`${API_URL}/api/reports/${r.id}/download`} className="inline-flex h-8 items-center gap-1.5 rounded-[10px] px-3 text-[12.5px] font-medium text-soft hover:bg-white/5 hover:text-fg">
                      <Download className="size-3.5" /> {t(".md")}
                    </a>
                    <Button size="sm" variant="ghost" aria-label={t("Delete report")} icon={<Trash2 className="size-3.5" />} unavailable={writeBlocked} onClick={() => setDeleting(r)} />
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        </div>
      )}

      <Modal open={viewing !== null} onClose={() => setViewing(null)} title={t(viewing?.title ?? "Report")} wide>
        {viewing?.content && <Markdown text={viewing.content} />}
      </Modal>
      <Modal
        open={deleting !== null}
        onClose={() => setDeleting(null)}
        title={t("Delete this report?")}
        footer={
          <>
            <Button onClick={() => setDeleting(null)}>{t("Cancel")}</Button>
            <Button variant="danger" onClick={() => void removeReport()}>{t("Delete report")}</Button>
          </>
        }
      >
        <p className="text-sm text-soft">“{t(deleting?.title)}{t("” will be removed permanently. The workflow it came from stays in the Workflow Monitor.")}</p>
      </Modal>
    </>
  );
}

function Mini({ label, value, bad }: { label: string; value: string; bad?: boolean }) {
  return (
    <div>
      <div className="text-[11px] text-muted">{label}</div>
      <div className={`num text-[15px] font-semibold ${bad ? "text-bad" : "text-fg"}`}>{value}</div>
    </div>
  );
}
