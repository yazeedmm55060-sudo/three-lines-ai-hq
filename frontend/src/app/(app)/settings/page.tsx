"use client";

import { KeyRound, Plus, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Badge, Button, Card, CardHeader, Empty, ErrorBox, Field, KV, Loading, Modal, Notice, PageHeader, Tabs, useToast } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { can, useAuth, useUser } from "@/lib/auth";
import { dateTime, duration, fullNumber, timeAgo } from "@/lib/format";
import type { Role, User } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { useT } from "@/lib/i18n";

interface SystemSettings {
  environment: string;
  database: string;
  providers: { name: string; configured: boolean; env_var: string; default_model: string; is_default: boolean; endpoint?: string | null }[];
  llm: { effort: string; max_tokens: number; request_timeout_s: number; anthropic_models: string[]; refusal_fallback: boolean };
  orchestration: Record<string, number>;
  documents: { embedding_provider: string; embedding_model: string; max_upload_mb: number; chunk_chars: number; chunk_overlap: number };
  odoo: { mode: string; writes_enabled: boolean };
  session_minutes: number;
  note: string;
}

interface AuditRow {
  id: string;
  actor_type: string;
  actor: string;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  detail: Record<string, unknown> | null;
  ip: string | null;
  created_at: string;
}

type Tab = "system" | "users" | "audit" | "account";

const LIMIT_LABELS: Record<string, [string, string]> = {
  max_agent_depth: ["Delegation depth", "How many levels an agent may delegate (CEO → agent → agent)."],
  max_agent_calls: ["Agent runs per request", "Hard cap on specialist runs in one workflow."],
  max_subtasks: ["Subtasks per plan", "The most tasks the CEO may plan."],
  max_tool_rounds: ["Tool rounds per agent", "Model/tool turns before an agent is stopped."],
  max_parallel_agents: ["Agents in parallel", "Tasks running at the same time."],
  max_retries: ["Retries", "Extra attempts after a retryable failure (rate limit, timeout, 5xx)."],
  agent_timeout_s: ["Agent timeout (s)", "Longest one agent run may take."],
  workflow_timeout_s: ["Workflow timeout (s)", "Longest a whole request may take."],
  workflow_token_budget: ["Token budget per request", "The workflow stops when this is used up."],
};

export default function SettingsPage() {
  const { t } = useT();
  const user = useUser();
  const isAdmin = can(user, "admin");
  const [tab, setTab] = useState<Tab>("system");
  return (
    <>
      <PageHeader title={t("System Settings")} description={t("Providers, guard rails, local users and the audit trail. Secrets are never shown here; only whether they are set.")} />
      <div className="mb-5">
        <Tabs
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "system", label: t("System") },
            { id: "users", label: t("Users") },
            { id: "audit", label: t("Audit log") },
            { id: "account", label: t("My account") },
          ]}
        />
      </div>
      {tab === "system" && <SystemTab isAdmin={isAdmin} />}
      {tab === "users" && (isAdmin ? <UsersTab me={user} /> : <Notice tone="info">{t("Managing users needs the admin role (you are")}{" "}{t(user.role)}).</Notice>)}
      {tab === "audit" && (isAdmin ? <AuditTab /> : <Notice tone="info">{t("The audit log is visible to administrators only (you are")}{" "}{t(user.role)}).</Notice>)}
      {tab === "account" && <AccountTab />}
    </>
  );
}

function SystemTab({ isAdmin }: { isAdmin: boolean }) {
  const { t } = useT();
  const settings = useApi<SystemSettings>("/api/settings");
  const [testing, setTesting] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, { ok: boolean; error?: string; model_count?: number; models?: string[] }>>({});
  const s = settings.data;

  async function test(name: string) {
    setTesting(name);
    try {
      const r = await api.post<{ ok: boolean; error?: string; model_count?: number; models?: string[] }>(`/api/settings/providers/${name}/test`);
      setResults((prev) => ({ ...prev, [name]: r }));
    } catch (e) {
      setResults((prev) => ({ ...prev, [name]: { ok: false, error: errorMessage(e) } }));
    } finally {
      setTesting(null);
    }
  }

  if (settings.error) return <ErrorBox message={settings.error} onRetry={settings.reload} />;
  if (!s) return <Loading />;
  const anyProvider = s.providers.some((p) => p.configured);

  return (
    <div className="space-y-5">
      {!anyProvider && (
        <Notice tone="warn" title={t("No AI provider is configured")}>
          {t("Add")}{" "}<span className="font-mono">{t("ANTHROPIC_API_KEY")}</span> {t("or")}{" "}<span className="font-mono">{t("OPENAI_API_KEY")}</span> {t("to")}{" "}<span className="font-mono">{t("ai-hq/.env")}</span> {t("and restart the backend. A Claude Code or claude.ai subscription does not include API access; keys come from the provider's developer console. Until a key is set, agent requests are refused rather than answered with placeholder text.")}
        </Notice>
      )}
      <Notice tone="info">{t(s.note)} {t("Keys cannot be entered in this interface by design, so they are never stored in the browser or the database.")}</Notice>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
        {s.providers.map((p) => {
          const r = results[p.name];
          return (
            <Card key={p.name} glow={p.configured}>
              <CardHeader
                title={<span className={p.endpoint ? undefined : "capitalize"}>{p.endpoint ? t(`${p.endpoint} (OpenAI-compatible)`) : t(p.name)}</span>}
                subtitle={t(p.is_default ? "Default provider for agents" : "Available as an alternative provider")}
                action={p.configured ? <Badge tone="ok">{t("Key set")}</Badge> : <Badge tone="warn">{t("No key")}</Badge>}
              />
              <div className="p-5">
                <KV k={t("Environment variable")}><span className="font-mono text-[12px]">{p.env_var}</span></KV>
                <KV k={t("Default model")}><span className="font-mono text-[12px]">{p.default_model}</span></KV>
                {p.endpoint && <KV k={t("Endpoint")}><span className="font-mono text-[12px]">{p.endpoint}</span></KV>}
                <div className="mt-4 flex items-center gap-3">
                  <Button
                    size="sm"
                    icon={<RefreshCw className="size-3.5" />}
                    loading={testing === p.name}
                    unavailable={t(!isAdmin ? "Needs the admin role." : !p.configured ? `Unavailable: ${p.env_var} is not set.` : undefined)}
                    onClick={() => void test(p.name)}
                  >
                    {t("Test connection")}
                  </Button>
                  <span className="text-[11px] text-muted">{t("Makes a real call to the provider's model list. Uses no tokens.")}</span>
                </div>
                {r && (
                  <div className="mt-3">
                    <Notice tone={r.ok ? "ok" : "bad"} title={t(r.ok ? `Key works: ${r.model_count} models available` : "Test failed")}>
                      {r.ok ? <span className="font-mono text-[11px]">{r.models?.slice(0, 12).join(", ")}{(r.model_count ?? 0) > 12 ? ", …" : ""}</span> : r.error}
                    </Notice>
                  </div>
                )}
              </div>
            </Card>
          );
        })}
      </div>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title={t("Orchestration guard rails")} subtitle={t("Enforced in code for every request. Change them in ai-hq/.env.")} />
          <div className="grid grid-cols-1 gap-x-8 p-5 md:grid-cols-2">
            {Object.entries(s.orchestration).map(([key, value]) => (
              <div key={key} className="border-b border-line/50 py-2.5">
                <div className="flex items-baseline justify-between gap-3 text-[13px]">
                  <span className="text-soft">{t(LIMIT_LABELS[key]?.[0] ?? key)}</span>
                  <span className="num font-semibold text-fg">{fullNumber(value)}</span>
                </div>
                <div className="text-[11px] text-muted">{t(LIMIT_LABELS[key]?.[1])}</div>
              </div>
            ))}
          </div>
        </Card>
        <div className="space-y-5">
          <Card>
            <CardHeader title={t("Models")} action={<Link href="/agents" className="text-xs text-accent hover:underline">{t("Per-agent settings")}</Link>} />
            <div className="p-5">
              <KV k={t("Default effort")}>{s.llm.effort}</KV>
              <KV k={t("Max output tokens")}><span className="num">{fullNumber(s.llm.max_tokens)}</span></KV>
              <KV k={t("Request timeout")}><span className="num">{duration(s.llm.request_timeout_s * 1000)}</span></KV>
              <KV k={t("Refusal fallback")}>{t(s.llm.refusal_fallback ? "On" : "Off")}</KV>
            </div>
          </Card>
          <Card>
            <CardHeader title={t("Platform")} />
            <div className="p-5">
              <KV k={t("Environment")}>{s.environment}</KV>
              <KV k={t("Database")}>{s.database}</KV>
              <KV k={t("Embeddings")}><span className="break-all font-mono text-[11px]">{s.documents.embedding_model}</span></KV>
              <KV k={t("Upload limit")}>{s.documents.max_upload_mb} {t("MB")}</KV>
              <KV k={t("Odoo")}>{t(s.odoo.mode === "mock" ? "Demo data" : "Live")} · {t(s.odoo.writes_enabled ? "writes enabled" : "read-only")}</KV>
              <KV k={t("Session length")}>{Math.round(s.session_minutes / 60)} {t("hours")}</KV>
            </div>
          </Card>
        </div>
      </div>
      {s.database.startsWith("sqlite") && (
        <Notice tone="warn" title={t("Running on the SQLite development fallback")}>
          {t("PostgreSQL with pgvector is the intended database. This preview mode stores data in a local file and compares vectors in Python. Install Docker, run")}{" "}<span className="font-mono">{t("docker compose up -d")}</span> {t("and start the backend without")}{" "}<span className="font-mono">{t("--sqlite")}</span> {t("to use PostgreSQL.")}
        </Notice>
      )}
    </div>
  );
}

function UsersTab({ me }: { me: User }) {
  const { t } = useT();
  const toast = useToast();
  const users = useApi<User[]>("/api/users");
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({ username: "", full_name: "", password: "", role: "operator" as Role });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resetFor, setResetFor] = useState<User | null>(null);
  const [newPassword, setNewPassword] = useState("");

  async function create(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/api/users", form);
      toast("ok", t(`User ${form.username} created.`));
      setCreating(false);
      setForm({ username: "", full_name: "", password: "", role: "operator" });
      users.reload();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function patch(u: User, body: Record<string, unknown>, okText: string) {
    try {
      await api.patch(`/api/users/${u.id}`, body);
      toast("ok", t(okText));
      users.reload();
      return true;
    } catch (err) {
      toast("bad", errorMessage(err));
      return false;
    }
  }

  return (
    <Card>
      <CardHeader
        title={t("Local users")}
        subtitle={t("viewer: read only · operator: run requests and upload · admin: approve, configure, manage users")}
        action={<Button size="sm" variant="primary" icon={<Plus className="size-4" />} onClick={() => { setError(null); setCreating(true); }}>{t("Add user")}</Button>}
      />
      {users.error && <div className="p-4"><ErrorBox message={users.error} onRetry={users.reload} /></div>}
      {users.loading && !users.data && <Loading />}
      {users.data && (
        <div className="overflow-x-auto">
          <table className="tbl">
            <thead><tr><th>{t("User")}</th><th>{t("Role")}</th><th>{t("Status")}</th><th>{t("Last sign-in")}</th><th /></tr></thead>
            <tbody>
              {users.data.map((u) => (
                <tr key={u.id}>
                  <td>
                    <div className="font-medium text-fg">{u.username}{u.id === me.id && <span className="ms-2 text-[11px] text-muted">{t("(you)")}</span>}</div>
                    <div className="text-[11px] text-muted">{u.full_name || "–"}</div>
                  </td>
                  <td>
                    <select className="input h-8 w-auto py-0 text-xs" value={u.role} aria-label={t(`Role of ${u.username}`)} onChange={(e) => void patch(u, { role: e.target.value }, `${u.username} is now ${e.target.value}.`)}>
                      <option value="viewer">{t("viewer")}</option>
                      <option value="operator">{t("operator")}</option>
                      <option value="admin">{t("admin")}</option>
                    </select>
                  </td>
                  <td>{u.is_active ? <Badge tone="ok">{t("Active")}</Badge> : <Badge tone="bad">{t("Disabled")}</Badge>}</td>
                  <td className="whitespace-nowrap text-muted">{u.last_login_at ? timeAgo(u.last_login_at) : t("never")}</td>
                  <td className="whitespace-nowrap text-end">
                    <Button size="sm" variant="ghost" icon={<KeyRound className="size-3.5" />} onClick={() => { setNewPassword(""); setError(null); setResetFor(u); }}>{t("Set password")}</Button>
                    <Button size="sm" variant="ghost" onClick={() => void patch(u, { is_active: !u.is_active }, u.is_active ? `${u.username} disabled.` : `${u.username} enabled.`)}>
                      {t(u.is_active ? "Disable" : "Enable")}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal open={creating} onClose={() => setCreating(false)} title={t("Add a user")}>
        <form onSubmit={create} className="space-y-4">
          <Field label={t("Username")} hint={t("3–64 characters: letters, digits, dot, dash, underscore.")}>
            <input className="input" required minLength={3} maxLength={64} autoComplete="off" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
          </Field>
          <Field label={t("Full name (optional)")}>
            <input className="input" maxLength={128} autoComplete="off" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
          </Field>
          <Field label={t("Role")}>
            <select className="input" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
              <option value="viewer">{t("viewer")}</option>
              <option value="operator">{t("operator")}</option>
              <option value="admin">{t("admin")}</option>
            </select>
          </Field>
          <Field label={t("Initial password")} hint={t("At least 10 characters, mixing letters with digits or symbols.")}>
            <input className="input" type="password" required autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          </Field>
          {error && <Notice tone="bad">{error}</Notice>}
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => setCreating(false)}>{t("Cancel")}</Button>
            <Button type="submit" variant="primary" loading={busy}>{t("Create user")}</Button>
          </div>
        </form>
      </Modal>

      <Modal open={resetFor !== null} onClose={() => setResetFor(null)} title={t(`Set a new password for ${resetFor?.username ?? ""}`)}>
        <form
          className="space-y-4"
          onSubmit={async (e) => {
            e.preventDefault();
            if (resetFor && (await patch(resetFor, { password: newPassword }, "Password changed."))) setResetFor(null);
          }}
        >
          <Field label={t("New password")} hint={t("At least 10 characters, mixing letters with digits or symbols.")}>
            <input className="input" type="password" required autoComplete="new-password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} />
          </Field>
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => setResetFor(null)}>{t("Cancel")}</Button>
            <Button type="submit" variant="primary">{t("Set password")}</Button>
          </div>
        </form>
      </Modal>
    </Card>
  );
}

function AuditTab() {
  const { t } = useT();
  const [action, setAction] = useState("");
  const audit = useApi<AuditRow[]>(`/api/audit?limit=200${action ? `&action=${action}` : ""}`);
  const groups: [string, string][] = [
    ["auth", "Sign-in"], ["workflow", "Workflows"], ["approval", "Approvals"], ["agent", "Agents"],
    ["document", "Documents"], ["odoo", "Odoo"], ["user", "Users"], ["provider", "AI providers"],
    ["report", "Reports"], ["conversation", "Conversations"],
  ];
  return (
    <Card>
      <CardHeader
        title={t("Audit log")}
        subtitle={t("Append-only. Passwords, keys and tokens are redacted before anything is stored.")}
        action={
          <div className="flex items-center gap-2">
            <select className="input h-8 w-auto py-0 text-xs" value={action} onChange={(e) => setAction(e.target.value)} aria-label={t("Filter by area")}>
              <option value="">{t("All areas")}</option>
              {groups.map(([g, label]) => <option key={g} value={g}>{t(label)}</option>)}
            </select>
            <Button size="sm" icon={<RefreshCw className="size-3.5" />} onClick={audit.reload}>{t("Refresh")}</Button>
          </div>
        }
      />
      {audit.error && <div className="p-4"><ErrorBox message={audit.error} onRetry={audit.reload} /></div>}
      {audit.loading && !audit.data && <Loading />}
      {audit.data?.length === 0 && <Empty title={t("No entries")} />}
      {audit.data && audit.data.length > 0 && (
        <div className="overflow-x-auto">
          <table className="tbl">
            <thead><tr><th>{t("When")}</th><th>{t("Actor")}</th><th>{t("Action")}</th><th>{t("Target")}</th><th>{t("Detail")}</th><th>{t("IP")}</th></tr></thead>
            <tbody>
              {audit.data.map((a) => (
                <tr key={a.id}>
                  <td className="whitespace-nowrap text-muted">{dateTime(a.created_at)}</td>
                  <td className="whitespace-nowrap">{a.actor} <span className="text-[11px] text-muted">({a.actor_type})</span></td>
                  <td className="whitespace-nowrap font-mono text-[12px] text-fg">{a.action}</td>
                  <td className="whitespace-nowrap text-[12px]">{a.resource_type ? `${a.resource_type}${a.resource_id ? ` ${a.resource_id.slice(0, 8)}` : ""}` : "–"}</td>
                  <td className="max-w-[360px] truncate font-mono text-[11px] text-muted" title={a.detail ? JSON.stringify(a.detail) : ""}>{a.detail ? JSON.stringify(a.detail) : "–"}</td>
                  <td className="whitespace-nowrap font-mono text-[11px] text-muted">{a.ip ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function AccountTab() {
  const { t } = useT();
  const user = useUser();
  const { logout } = useAuth();
  const toast = useToast();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post("/api/auth/change-password", { current_password: current, new_password: next });
      toast("ok", t("Password changed."));
      setCurrent("");
      setNext("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
      <Card>
        <CardHeader title={t("Signed in")} />
        <div className="p-5">
          <KV k={t("Username")}>{user.username}</KV>
          <KV k={t("Full name")}>{user.full_name || "–"}</KV>
          <KV k={t("Role")}><span className="capitalize">{t(user.role)}</span></KV>
          <KV k={t("Last sign-in")}>{dateTime(user.last_login_at)}</KV>
          <Button className="mt-4" onClick={() => void logout()}>{t("Sign out")}</Button>
        </div>
      </Card>
      <Card>
        <CardHeader title={t("Change password")} />
        <form onSubmit={submit} className="space-y-4 p-5">
          <Field label={t("Current password")}>
            <input className="input" type="password" required autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
          </Field>
          <Field label={t("New password")} hint={t("At least 10 characters, mixing letters with digits or symbols.")}>
            <input className="input" type="password" required autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
          </Field>
          {error && <Notice tone="bad">{error}</Notice>}
          <Button type="submit" variant="primary" loading={busy} disabled={!current || !next}>{t("Change password")}</Button>
        </form>
      </Card>
    </div>
  );
}
