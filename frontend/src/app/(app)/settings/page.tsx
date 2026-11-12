"use client";

import { KeyRound, Plus, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Badge, Button, Card, CardHeader, Empty, ErrorBox, Field, KV, Loading, Modal, Notice, PageHeader, Tabs, useToast } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { can, useAuth, useUser } from "@/lib/auth";
import { dateTime, fullNumber, timeAgo } from "@/lib/format";
import type { Role, User } from "@/lib/types";
import { useApi } from "@/lib/useApi";

interface SystemSettings {
  environment: string;
  database: string;
  providers: { name: string; configured: boolean; env_var: string; default_model: string; is_default: boolean }[];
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
  const user = useUser();
  const isAdmin = can(user, "admin");
  const [tab, setTab] = useState<Tab>("system");
  return (
    <>
      <PageHeader title="System Settings" description="Providers, guard rails, local users and the audit trail. Secrets are never shown here; only whether they are set." />
      <div className="mb-5">
        <Tabs
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "system", label: "System" },
            { id: "users", label: "Users" },
            { id: "audit", label: "Audit log" },
            { id: "account", label: "My account" },
          ]}
        />
      </div>
      {tab === "system" && <SystemTab isAdmin={isAdmin} />}
      {tab === "users" && (isAdmin ? <UsersTab me={user} /> : <Notice tone="info">Managing users needs the admin role (you are {user.role}).</Notice>)}
      {tab === "audit" && (isAdmin ? <AuditTab /> : <Notice tone="info">The audit log is visible to administrators only (you are {user.role}).</Notice>)}
      {tab === "account" && <AccountTab />}
    </>
  );
}

function SystemTab({ isAdmin }: { isAdmin: boolean }) {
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
        <Notice tone="warn" title="No AI provider is configured">
          Add <span className="font-mono">ANTHROPIC_API_KEY</span> or <span className="font-mono">OPENAI_API_KEY</span> to <span className="font-mono">ai-hq/.env</span> and restart the backend. A Claude Code or claude.ai subscription does not include API access; keys come from the provider's developer console. Until a key is set, agent requests are refused rather than answered with placeholder text.
        </Notice>
      )}
      <Notice tone="info">{s.note} Keys cannot be entered in this interface by design, so they are never stored in the browser or the database.</Notice>

      <div className="grid gap-5 xl:grid-cols-2">
        {s.providers.map((p) => {
          const r = results[p.name];
          return (
            <Card key={p.name} glow={p.configured}>
              <CardHeader
                title={<span className="capitalize">{p.name}</span>}
                subtitle={p.is_default ? "Default provider for agents" : "Available as an alternative provider"}
                action={p.configured ? <Badge tone="ok">Key set</Badge> : <Badge tone="warn">No key</Badge>}
              />
              <div className="p-5">
                <KV k="Environment variable"><span className="font-mono text-[12px]">{p.env_var}</span></KV>
                <KV k="Default model"><span className="font-mono text-[12px]">{p.default_model}</span></KV>
                <div className="mt-4 flex items-center gap-3">
                  <Button
                    size="sm"
                    icon={<RefreshCw className="size-3.5" />}
                    loading={testing === p.name}
                    unavailable={!isAdmin ? "Needs the admin role." : !p.configured ? `Unavailable: ${p.env_var} is not set.` : undefined}
                    onClick={() => void test(p.name)}
                  >
                    Test connection
                  </Button>
                  <span className="text-[11px] text-muted">Makes a real call to the provider's model list. Uses no tokens.</span>
                </div>
                {r && (
                  <div className="mt-3">
                    <Notice tone={r.ok ? "ok" : "bad"} title={r.ok ? `Key works: ${r.model_count} models available` : "Test failed"}>
                      {r.ok ? <span className="font-mono text-[11px]">{r.models?.slice(0, 12).join(", ")}{(r.model_count ?? 0) > 12 ? ", …" : ""}</span> : r.error}
                    </Notice>
                  </div>
                )}
              </div>
            </Card>
          );
        })}
      </div>

      <div className="grid gap-5 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title="Orchestration guard rails" subtitle="Enforced in code for every request. Change them in ai-hq/.env." />
          <div className="grid gap-x-8 p-5 md:grid-cols-2">
            {Object.entries(s.orchestration).map(([key, value]) => (
              <div key={key} className="border-b border-line/50 py-2.5">
                <div className="flex items-baseline justify-between gap-3 text-[13px]">
                  <span className="text-soft">{LIMIT_LABELS[key]?.[0] ?? key}</span>
                  <span className="num font-semibold text-fg">{fullNumber(value)}</span>
                </div>
                <div className="text-[11px] text-muted">{LIMIT_LABELS[key]?.[1]}</div>
              </div>
            ))}
          </div>
        </Card>
        <div className="space-y-5">
          <Card>
            <CardHeader title="Models" action={<Link href="/agents" className="text-xs text-accent hover:underline">Per-agent settings</Link>} />
            <div className="p-5">
              <KV k="Default effort">{s.llm.effort}</KV>
              <KV k="Max output tokens"><span className="num">{fullNumber(s.llm.max_tokens)}</span></KV>
              <KV k="Request timeout"><span className="num">{s.llm.request_timeout_s}s</span></KV>
              <KV k="Refusal fallback">{s.llm.refusal_fallback ? "On" : "Off"}</KV>
            </div>
          </Card>
          <Card>
            <CardHeader title="Platform" />
            <div className="p-5">
              <KV k="Environment">{s.environment}</KV>
              <KV k="Database">{s.database}</KV>
              <KV k="Embeddings"><span className="break-all font-mono text-[11px]">{s.documents.embedding_model}</span></KV>
              <KV k="Upload limit">{s.documents.max_upload_mb} MB</KV>
              <KV k="Odoo">{s.odoo.mode === "mock" ? "Demo data" : "Live"} · {s.odoo.writes_enabled ? "writes enabled" : "read-only"}</KV>
              <KV k="Session length">{Math.round(s.session_minutes / 60)} hours</KV>
            </div>
          </Card>
        </div>
      </div>
      {s.database.startsWith("sqlite") && (
        <Notice tone="warn" title="Running on the SQLite development fallback">
          PostgreSQL with pgvector is the intended database. This preview mode stores data in a local file and compares vectors in Python. Install Docker, run <span className="font-mono">docker compose up -d</span> and start the backend without <span className="font-mono">--sqlite</span> to use PostgreSQL.
        </Notice>
      )}
    </div>
  );
}

function UsersTab({ me }: { me: User }) {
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
      toast("ok", `User ${form.username} created.`);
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
      toast("ok", okText);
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
        title="Local users"
        subtitle="viewer: read only · operator: run requests and upload · admin: approve, configure, manage users"
        action={<Button size="sm" variant="primary" icon={<Plus className="size-4" />} onClick={() => { setError(null); setCreating(true); }}>Add user</Button>}
      />
      {users.error && <div className="p-4"><ErrorBox message={users.error} onRetry={users.reload} /></div>}
      {users.loading && !users.data && <Loading />}
      {users.data && (
        <div className="overflow-x-auto">
          <table className="tbl">
            <thead><tr><th>User</th><th>Role</th><th>Status</th><th>Last sign-in</th><th /></tr></thead>
            <tbody>
              {users.data.map((u) => (
                <tr key={u.id}>
                  <td>
                    <div className="font-medium text-fg">{u.username}{u.id === me.id && <span className="ml-2 text-[11px] text-muted">(you)</span>}</div>
                    <div className="text-[11px] text-muted">{u.full_name || "–"}</div>
                  </td>
                  <td>
                    <select className="input h-8 w-auto py-0 text-xs" value={u.role} aria-label={`Role of ${u.username}`} onChange={(e) => void patch(u, { role: e.target.value }, `${u.username} is now ${e.target.value}.`)}>
                      <option value="viewer">viewer</option>
                      <option value="operator">operator</option>
                      <option value="admin">admin</option>
                    </select>
                  </td>
                  <td>{u.is_active ? <Badge tone="ok">Active</Badge> : <Badge tone="bad">Disabled</Badge>}</td>
                  <td className="whitespace-nowrap text-muted">{u.last_login_at ? timeAgo(u.last_login_at) : "never"}</td>
                  <td className="whitespace-nowrap text-right">
                    <Button size="sm" variant="ghost" icon={<KeyRound className="size-3.5" />} onClick={() => { setNewPassword(""); setError(null); setResetFor(u); }}>Set password</Button>
                    <Button size="sm" variant="ghost" onClick={() => void patch(u, { is_active: !u.is_active }, u.is_active ? `${u.username} disabled.` : `${u.username} enabled.`)}>
                      {u.is_active ? "Disable" : "Enable"}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal open={creating} onClose={() => setCreating(false)} title="Add a user">
        <form onSubmit={create} className="space-y-4">
          <Field label="Username" hint="3–64 characters: letters, digits, dot, dash, underscore.">
            <input className="input" required minLength={3} maxLength={64} autoComplete="off" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
          </Field>
          <Field label="Full name (optional)">
            <input className="input" maxLength={128} autoComplete="off" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
          </Field>
          <Field label="Role">
            <select className="input" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
              <option value="viewer">viewer</option>
              <option value="operator">operator</option>
              <option value="admin">admin</option>
            </select>
          </Field>
          <Field label="Initial password" hint="At least 10 characters, mixing letters with digits or symbols.">
            <input className="input" type="password" required autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          </Field>
          {error && <Notice tone="bad">{error}</Notice>}
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => setCreating(false)}>Cancel</Button>
            <Button type="submit" variant="primary" loading={busy}>Create user</Button>
          </div>
        </form>
      </Modal>

      <Modal open={resetFor !== null} onClose={() => setResetFor(null)} title={`Set a new password for ${resetFor?.username ?? ""}`}>
        <form
          className="space-y-4"
          onSubmit={async (e) => {
            e.preventDefault();
            if (resetFor && (await patch(resetFor, { password: newPassword }, "Password changed."))) setResetFor(null);
          }}
        >
          <Field label="New password" hint="At least 10 characters, mixing letters with digits or symbols.">
            <input className="input" type="password" required autoComplete="new-password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} />
          </Field>
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => setResetFor(null)}>Cancel</Button>
            <Button type="submit" variant="primary">Set password</Button>
          </div>
        </form>
      </Modal>
    </Card>
  );
}

function AuditTab() {
  const [action, setAction] = useState("");
  const audit = useApi<AuditRow[]>(`/api/audit?limit=200${action ? `&action=${action}` : ""}`);
  const groups = ["auth", "workflow", "approval", "agent", "document", "odoo", "user", "provider", "report", "conversation"];
  return (
    <Card>
      <CardHeader
        title="Audit log"
        subtitle="Append-only. Passwords, keys and tokens are redacted before anything is stored."
        action={
          <div className="flex items-center gap-2">
            <select className="input h-8 w-auto py-0 text-xs" value={action} onChange={(e) => setAction(e.target.value)} aria-label="Filter by area">
              <option value="">All areas</option>
              {groups.map((g) => <option key={g} value={g}>{g}</option>)}
            </select>
            <Button size="sm" icon={<RefreshCw className="size-3.5" />} onClick={audit.reload}>Refresh</Button>
          </div>
        }
      />
      {audit.error && <div className="p-4"><ErrorBox message={audit.error} onRetry={audit.reload} /></div>}
      {audit.loading && !audit.data && <Loading />}
      {audit.data?.length === 0 && <Empty title="No entries" />}
      {audit.data && audit.data.length > 0 && (
        <div className="overflow-x-auto">
          <table className="tbl">
            <thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Target</th><th>Detail</th><th>IP</th></tr></thead>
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
      toast("ok", "Password changed.");
      setCurrent("");
      setNext("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-5 xl:grid-cols-2">
      <Card>
        <CardHeader title="Signed in" />
        <div className="p-5">
          <KV k="Username">{user.username}</KV>
          <KV k="Full name">{user.full_name || "–"}</KV>
          <KV k="Role"><span className="capitalize">{user.role}</span></KV>
          <KV k="Last sign-in">{dateTime(user.last_login_at)}</KV>
          <Button className="mt-4" onClick={() => void logout()}>Sign out</Button>
        </div>
      </Card>
      <Card>
        <CardHeader title="Change password" />
        <form onSubmit={submit} className="space-y-4 p-5">
          <Field label="Current password">
            <input className="input" type="password" required autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
          </Field>
          <Field label="New password" hint="At least 10 characters, mixing letters with digits or symbols.">
            <input className="input" type="password" required autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
          </Field>
          {error && <Notice tone="bad">{error}</Notice>}
          <Button type="submit" variant="primary" loading={busy} disabled={!current || !next}>Change password</Button>
        </form>
      </Card>
    </div>
  );
}
