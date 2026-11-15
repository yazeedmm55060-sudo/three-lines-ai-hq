"use client";

import { CircleCheck, CircleX, Lock, Plug, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { OdooRecords } from "@/components/business";
import { Badge, Button, Card, CardHeader, DemoBadge, ErrorBox, KV, Loading, Modal, Notice, PageHeader, Tabs, cx, useToast } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { denied, useUser } from "@/lib/auth";
import { useApi } from "@/lib/useApi";
import { useT } from "@/lib/i18n";

interface OdooStatus {
  mode: "mock" | "live";
  connected: boolean;
  server_version?: string;
  protocol?: string;
  error?: string;
  note?: string;
  warnings?: string[];
  configured_mode: string;
  writes_enabled: boolean;
  live_settings_present: Record<string, boolean>;
  resources: { key: string; label: string; model: string; fields: string[]; writable: string[]; count: number | null }[];
}

export default function OdooPage() {
  const { t } = useT();
  const user = useUser();
  const toast = useToast();
  const status = useApi<OdooStatus>("/api/odoo/status");
  const [resource, setResource] = useState("invoices");
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<Record<string, any> | null>(null);
  const [switchTo, setSwitchTo] = useState<"mock" | "live" | null>(null);
  const [switching, setSwitching] = useState(false);
  const s = status.data;
  const adminOnly = denied(user, "admin");
  const liveReady = s ? Object.values(s.live_settings_present).every(Boolean) : false;

  async function test() {
    setTesting(true);
    setTestResult(null);
    try {
      setTestResult(await api.post<Record<string, any>>("/api/odoo/test"));
      status.reload();
    } catch (e) {
      toast("bad", errorMessage(e));
    } finally {
      setTesting(false);
    }
  }

  async function changeMode() {
    if (!switchTo) return;
    setSwitching(true);
    try {
      await api.post("/api/odoo/mode", { mode: switchTo });
      toast("ok", t(switchTo === "live" ? "Switched to the live Odoo server." : "Switched to demo data."));
      setSwitchTo(null);
      setTestResult(null);
      status.reload();
    } catch (e) {
      toast("bad", errorMessage(e));
    } finally {
      setSwitching(false);
    }
  }

  return (
    <>
      <PageHeader
        title={t("Odoo Integration")}
        description={t("The ERP adapter the agents read from. It starts in demo mode with fictional data; a real Odoo server is configured in ai-hq/.env.")}
        actions={
          <Button icon={<RefreshCw className="size-4" />} loading={testing} unavailable={adminOnly} onClick={() => void test()}>
            {t("Test connection")}
          </Button>
        }
      />
      {status.error && <ErrorBox message={status.error} onRetry={status.reload} />}
      {!s && status.loading && <Loading />}
      {s && (
        <div className="space-y-5">
          {s.mode === "mock" && (
            <Notice tone="warn" title={t("Demo mode: no Odoo server is connected")}>
              {t("Every employee, invoice, order and project shown in this system is fictional sample data generated on this computer. Figures on the Finance and HR pages and in agent answers come from it until live mode is enabled.")}
            </Notice>
          )}
          {s.mode === "live" && !s.connected && <Notice tone="bad" title={t("The live Odoo server is not reachable")}>{s.error}</Notice>}
          {s.warnings?.map((w) => <Notice key={w} tone="warn">{w}</Notice>)}
          {testResult && (
            <Notice tone={testResult.connected ? "ok" : "bad"} title={t(testResult.connected ? "Connection test passed" : "Connection test failed")}>
              {t(testResult.connected
                ? testResult.mode === "mock"
                  ? "The demo adapter answered. This does not test a real Odoo server; switch to live mode to test one."
                  : `Odoo ${testResult.server_version} answered over ${testResult.protocol}.`
                : testResult.error)}
            </Notice>
          )}

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
            <Card glow={s.connected}>
              <CardHeader title={t("Connection")} action={<Plug className="size-4 text-muted" />} />
              <div className="p-5">
                <div className="mb-3 flex items-center gap-2">
                  {s.connected ? <CircleCheck className="size-5 text-ok" /> : <CircleX className="size-5 text-bad" />}
                  <span className="text-[15px] font-semibold">{t(s.mode === "mock" ? "Demo adapter" : s.connected ? "Connected" : "Not connected")}</span>
                  {s.mode === "mock" ? <DemoBadge /> : <Badge tone="ok">{t("LIVE")}</Badge>}
                </div>
                <KV k={t("Active mode")}>{s.mode}</KV>
                <KV k={t("Default in .env")}>{s.configured_mode}</KV>
                <KV k={t("Server version")}>{s.server_version ?? "–"}</KV>
                <KV k={t("Protocol")}>{s.protocol ?? "–"}</KV>
                <div className="mt-4 flex gap-2">
                  <Button size="sm" className="flex-1" variant={s.mode === "mock" ? "primary" : "secondary"} disabled={s.mode === "mock"} unavailable={adminOnly} onClick={() => setSwitchTo("mock")}>
                    {t("Use demo data")}
                  </Button>
                  <Button
                    size="sm"
                    className="flex-1"
                    variant={s.mode === "live" ? "primary" : "secondary"}
                    disabled={s.mode === "live"}
                    unavailable={t(adminOnly ?? (liveReady ? undefined : "Unavailable: set ODOO_URL, ODOO_DB, ODOO_USERNAME and ODOO_API_KEY in ai-hq/.env first."))}
                    onClick={() => setSwitchTo("live")}
                  >
                    {t("Use live Odoo")}
                  </Button>
                </div>
              </div>
            </Card>

            <Card>
              <CardHeader title={t("Live server settings")} subtitle={t("Read from ai-hq/.env on the backend")} />
              <div className="p-5">
                {Object.entries(s.live_settings_present).map(([key, present]) => (
                  <div key={key} className="flex items-center justify-between border-b border-line/50 py-2 text-[13px] last:border-0">
                    <span className="font-mono text-[12px] text-soft">{key}</span>
                    {present ? <Badge tone="ok">{t("set")}</Badge> : <Badge>{t("not set")}</Badge>}
                  </div>
                ))}
                <p className="mt-3 text-[12px] leading-relaxed text-muted">
                  {t("Only whether each value is set is shown. The URL, database, user and API key never leave the backend. Edit the file and restart the backend to change them.")}
                </p>
              </div>
            </Card>

            <Card>
              <CardHeader title={t("Write protection")} action={<Lock className="size-4 text-muted" />} />
              <div className="space-y-3 p-5 text-[13px]">
                <div className="flex items-center gap-2">
                  <Badge tone={s.writes_enabled ? "warn" : "ok"}>{t(s.writes_enabled ? "Writes enabled" : "Read-only")}</Badge>
                  <span className="font-mono text-[11.5px] text-muted">{t("ODOO_ALLOW_WRITE=")}{String(s.writes_enabled)}</span>
                </div>
                <p className="leading-relaxed text-muted">
                  {t("Agents can never write to Odoo. They can only propose a change, which waits in the")}{" "}
                  <Link href="/approvals" className="text-accent hover:underline">{t("Approval Center")}</Link> {t("for an administrator.")}{" "}
                  {t(s.writes_enabled ? "An approved change is then written to Odoo." : "While read-only, even an approved change is recorded but not written.")}
                </p>
                <p className="leading-relaxed text-muted">{t("Only the fields listed as writable below can ever be changed.")}</p>
              </div>
            </Card>
          </div>

          <Card>
            <CardHeader title={t("Resources")} subtitle={t("What the adapter exposes, in one normalised shape for every Odoo version")} />
            <div className="overflow-x-auto">
              <table className="tbl">
                <thead><tr><th>{t("Resource")}</th><th>{t("Odoo model")}</th><th>{t("Records")}</th><th>{t("Fields read")}</th><th>{t("Writable after approval")}</th></tr></thead>
                <tbody>
                  {s.resources.map((r) => (
                    <tr key={r.key} className={cx("clickable", resource === r.key && "bg-accent/5")} onClick={() => setResource(r.key)}>
                      <td className="font-medium text-fg">{t(r.label)}</td>
                      <td className="font-mono text-[12px]">{r.model}</td>
                      <td className="num">{r.count ?? "–"}</td>
                      <td className="max-w-[360px] text-[12px] text-muted">{r.fields.join(", ")}</td>
                      <td className="text-[12px]">{r.writable.length ? r.writable.join(", ") : <span className="text-muted">{t("none")}</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card>
            <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-4">
              <h2 className="text-[15px] font-semibold">{t("Record browser")}</h2>
              <Tabs value={resource} onChange={setResource} tabs={s.resources.map((r) => ({ id: r.key, label: r.label }))} />
            </div>
            <OdooRecords resource={resource} />
          </Card>

          <Notice tone="info" title={t("Live integration status")}>
            {t("The live adapter supports XML-RPC (Odoo 18 and older) and the JSON-2 API (Odoo 19+), chosen from the server version. It has not yet been run against a real Odoo server from this installation, so treat the first live connection as a test.")}
          </Notice>
        </div>
      )}

      <Modal
        open={switchTo !== null}
        onClose={() => setSwitchTo(null)}
        title={t(switchTo === "live" ? "Switch to the live Odoo server?" : "Switch to demo data?")}
        footer={
          <>
            <Button onClick={() => setSwitchTo(null)}>{t("Cancel")}</Button>
            <Button variant="primary" loading={switching} onClick={() => void changeMode()}>{t("Switch")}</Button>
          </>
        }
      >
        <p className="text-sm leading-relaxed text-soft">
          {t(switchTo === "live"
            ? "Agents and dashboards will read real company records from the Odoo server configured in ai-hq/.env. Writes still need an approval."
            : "Agents and dashboards will read fictional sample data. Nothing is sent to an Odoo server.")}
        </p>
      </Modal>
    </>
  );
}
