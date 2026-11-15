"use client";

import { Check, ShieldCheck, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { AgentChip, Badge, Button, Card, Empty, ErrorBox, Field, Loading, Modal, Notice, PageHeader, StatusPill, Tabs, useToast } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { denied, useUser } from "@/lib/auth";
import { dateTime, timeAgo, titleCase } from "@/lib/format";
import { useLiveRefresh } from "@/lib/live";
import type { Approval } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { useT } from "@/lib/i18n";

interface Listing {
  approvals: Approval[];
  counts: Record<string, number>;
  odoo_writes_enabled: boolean;
  odoo_mode: string;
}

type Tab = "pending" | "decided";

function Payload({ a }: { a: Approval }) {
  const { t } = useT();
  const p = a.payload ?? {};
  if (a.action_type === "odoo_write") {
    return (
      <div className="rounded-xl border border-line bg-black/25 p-3 text-[12.5px]">
        <div className="mb-2 text-muted">
          {t(titleCase(p.operation))} <span className="font-mono text-soft">{p.resource}</span>
          {p.record_id != null && <> {t("record")}{" "}<span className="font-mono text-soft">#{p.record_id}</span></>}
        </div>
        <table className="w-full">
          <tbody>
            {Object.entries(p.values ?? {}).map(([k, v]) => (
              <tr key={k}>
                <td className="py-0.5 pe-4 font-mono text-muted">{k}</td>
                <td className="py-0.5 font-mono text-fg">{String(v)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  if (a.action_type === "financial_transaction") {
    return <div className="num rounded-xl border border-line bg-black/25 p-3 text-[14px] font-semibold text-fg">{t(Number(p.amount).toLocaleString("en-US"))} {p.currency}</div>;
  }
  return null;
}

export default function ApprovalsPage() {
  const { t } = useT();
  const user = useUser();
  const toast = useToast();
  const list = useApi<Listing>("/api/approvals");
  const [tab, setTab] = useState<Tab>("pending");
  const [deciding, setDeciding] = useState<{ approval: Approval; action: "approve" | "reject" } | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const adminOnly = denied(user, "admin");
  useLiveRefresh(list.reload, ["approval.created", "approval.decided"], 250);

  const d = list.data;
  const pending = d?.approvals.filter((a) => a.status === "pending") ?? [];
  const decided = d?.approvals.filter((a) => a.status !== "pending") ?? [];
  const rows = tab === "pending" ? pending : decided;

  async function decide() {
    if (!deciding) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.post<Approval>(`/api/approvals/${deciding.approval.id}/${deciding.action}`, { note });
      if (deciding.action === "reject") toast("info", t("Request rejected."));
      else if (result.status === "executed") toast("ok", t("Approved and executed."));
      else if (result.status === "failed") toast("bad", t(`Approved, but execution failed: ${result.execution_result?.reason ?? ""}`));
      else toast("info", t("Approved. Nothing was executed (see the entry for why)."));
      setDeciding(null);
      setNote("");
      list.reload();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader title={t("Human Approval Center")} description={t("Agents cannot change company systems. Anything they want to change waits here for an administrator's decision, and every decision is written to the audit log.")} />
      {list.error && <ErrorBox message={list.error} onRetry={list.reload} />}
      {!d && list.loading && <Loading />}
      {d && (
        <div className="space-y-5">
          {!d.odoo_writes_enabled && (
            <Notice tone="info" title={t("Odoo is read-only")}>
              {t("Approving an Odoo change records your decision but does not write anything, because")}{" "}<span className="font-mono">{t("ODOO_ALLOW_WRITE=false")}</span>{t(". See")}{" "}<Link href="/odoo" className="text-accent hover:underline">{t("Odoo Integration")}</Link>.
            </Notice>
          )}
          {d.odoo_writes_enabled && d.odoo_mode === "mock" && <Notice tone="warn" title={t("Demo mode")}>{t("Approved Odoo changes are applied to the fictional demo data only.")}</Notice>}
          {adminOnly && <Notice tone="info">{t("You can review requests. Only an administrator can approve or reject them.")}</Notice>}

          <Tabs value={tab} onChange={setTab} tabs={[{ id: "pending", label: t("Waiting for a decision"), count: pending.length }, { id: "decided", label: t("Decided"), count: decided.length }]} />

          {rows.length === 0 && (
            <Card>
              <Empty
                icon={<ShieldCheck className="size-6" />}
                title={t(tab === "pending" ? "Nothing is waiting for approval" : "No decisions yet")}
                body={t(tab === "pending" ? "When an agent proposes an Odoo change, a payment or another sensitive action, it appears here. Nothing has been proposed that is still open." : undefined)}
              />
            </Card>
          )}

          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            {rows.map((a) => (
              <Card key={a.id} className="flex flex-col p-5" glow={a.status === "pending"}>
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  <StatusPill status={a.status} />
                  <Badge tone={a.risk === "high" ? "bad" : a.risk === "medium" ? "warn" : "muted"}>{t(`${a.risk} risk`)}</Badge>
                  <Badge>{t(titleCase(a.action_type))}</Badge>
                  <span className="ms-auto text-[11px] text-muted">{timeAgo(a.created_at)}</span>
                </div>
                <h2 className="text-[15px] font-semibold text-fg" dir="auto">{t(a.title)}</h2>
                <p className="mt-1 text-[13px] leading-relaxed text-soft" dir="auto">{a.summary}</p>
                <div className="my-3"><Payload a={a} /></div>
                <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-muted">
                  {t("Proposed by")}{" "}<AgentChip agent={a.requested_by_agent} />
                  {a.workflow_id && <Link href={`/workflows?id=${a.workflow_id}`} className="text-accent hover:underline">{t("View the workflow")}</Link>}
                </div>

                {a.status === "pending" ? (
                  <div className="mt-4 flex gap-2 border-t border-line/70 pt-4">
                    <Button variant="primary" className="flex-1" icon={<Check className="size-4" />} unavailable={adminOnly} onClick={() => { setError(null); setNote(""); setDeciding({ approval: a, action: "approve" }); }}>
                      {t("Approve")}
                    </Button>
                    <Button variant="danger" className="flex-1" icon={<X className="size-4" />} unavailable={adminOnly} onClick={() => { setError(null); setNote(""); setDeciding({ approval: a, action: "reject" }); }}>
                      {t("Reject")}
                    </Button>
                  </div>
                ) : (
                  <div className="mt-4 space-y-2 border-t border-line/70 pt-3 text-[12px]">
                    <div className="text-muted">
                      {t(titleCase(a.status === "executed" || a.status === "failed" ? "approved" : a.status))} {t("by")}{" "}<span className="text-soft">{a.decided_by ?? "–"}</span> · {dateTime(a.decided_at)}
                    </div>
                    {a.decision_note && <div className="text-soft" dir="auto">“{a.decision_note}”</div>}
                    {a.execution_result && (
                      <Notice tone={a.execution_result.executed ? "ok" : a.status === "failed" ? "bad" : "info"}>
                        {t(a.execution_result.executed ? `Executed in Odoo${a.execution_result.demo ? " (demo data)" : ""}: record #${a.execution_result.id}.` : a.execution_result.reason)}
                      </Notice>
                    )}
                  </div>
                )}
              </Card>
            ))}
          </div>
        </div>
      )}

      <Modal
        open={deciding !== null}
        onClose={() => setDeciding(null)}
        title={t(deciding?.action === "approve" ? "Approve this request?" : "Reject this request?")}
        footer={
          <>
            <Button onClick={() => setDeciding(null)}>{t("Cancel")}</Button>
            <Button variant={deciding?.action === "approve" ? "primary" : "danger"} loading={busy} onClick={() => void decide()}>
              {t(deciding?.action === "approve" ? "Approve" : "Reject")}
            </Button>
          </>
        }
      >
        {deciding && (
          <div className="space-y-4">
            <p className="text-sm font-medium text-fg" dir="auto">{t(deciding.approval.title)}</p>
            <Payload a={deciding.approval} />
            {deciding.action === "approve" && (
              <Notice tone={deciding.approval.action_type === "odoo_write" && d?.odoo_writes_enabled ? "warn" : "info"}>
                {t(deciding.approval.action_type === "odoo_write"
                  ? d?.odoo_writes_enabled
                    ? `This will be written to Odoo${d.odoo_mode === "mock" ? " demo data" : ""} immediately.`
                    : "Odoo is read-only, so your approval is recorded but nothing is written."
                  : "This system does not carry out payments or other external actions. Your approval is recorded; perform the action in the source system.")}
              </Notice>
            )}
            <Field label={t("Note (optional)")}>
              <textarea className="input" rows={3} dir="auto" maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("Reason for the decision")} />
            </Field>
            {error && <Notice tone="bad">{error}</Notice>}
          </div>
        )}
      </Modal>
    </>
  );
}
