"use client";

import { CalendarClock, UserPlus, Users, Wallet } from "lucide-react";
import { useState } from "react";
import { AskAgent, OdooRecords, SourceBadge } from "@/components/business";
import { BarSeries, Donut, PALETTE } from "@/components/lazy";
import { Card, CardHeader, Empty, ErrorBox, Loading, Notice, PageHeader, Stat, Tabs } from "@/components/ui";
import { fullNumber, titleCase } from "@/lib/format";
import { useApi } from "@/lib/useApi";
import { useT } from "@/lib/i18n";

interface HR {
  source: string;
  as_of: string;
  headcount: number;
  by_department: { department: string; count: number }[];
  by_employment_type: { type: string; count: number }[];
  average_tenure_years: number | null;
  tenure_distribution: { bucket: string; count: number }[];
  new_hires_90d: { name: string; department: string; job_title: string; hire_date: string }[];
  open_expense_claims: { employee: string; count: number; amount: number }[];
}

export default function HRPage() {
  const { t } = useT();
  const hr = useApi<HR>("/api/hr/summary");
  const [tab, setTab] = useState<"employees" | "expenses">("employees");
  const h = hr.data;
  const claims = h?.open_expense_claims.reduce((n, c) => n + c.amount, 0) ?? 0;

  return (
    <>
      <PageHeader
        title={t("HR Workspace")}
        description={t("Headcount, structure, tenure and open expense claims computed from Odoo employee records.")}
        actions={
          <>
            <SourceBadge source={h?.source} />
            <AskAgent agent="hr" label={t("Ask the HR agent")} prompt="Summarise our workforce: headcount by department, recent hires and anything that needs attention." />
          </>
        }
      />
      {hr.error && <ErrorBox message={hr.error} onRetry={hr.reload} />}
      {!h && hr.loading && <Loading />}
      {h && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
            <Stat label={t("Headcount")} value={h.headcount} sub={`${h.by_department.length} departments`} icon={<Users className="size-4" />} />
            <Stat label={t("Average tenure")} value={h.average_tenure_years !== null ? `${h.average_tenure_years} yrs` : "–"} sub={h.average_tenure_years === null ? "Hire dates are not available from Odoo" : `as of ${h.as_of}`} icon={<CalendarClock className="size-4" />} tone="info" />
            <Stat label={t("New hires · 90 days")} value={h.new_hires_90d.length} sub="By hire date" icon={<UserPlus className="size-4" />} tone="ok" />
            <Stat label={t("Open expense claims")} value={fullNumber(Math.round(claims))} sub={`${h.open_expense_claims.reduce((n, c) => n + c.count, 0)} claims submitted or approved`} icon={<Wallet className="size-4" />} tone="warn" />
          </div>

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
            <Card className="xl:col-span-2">
              <CardHeader title={t("Headcount by department")} />
              <div className="p-4">
                <BarSeries data={h.by_department} xKey="department" horizontal height={Math.max(220, h.by_department.length * 38)} series={[{ key: "count", label: t("Employees"), color: "#f472b6" }]} />
              </div>
            </Card>
            <Card>
              <CardHeader title={t("Employment type")} />
              <div className="p-4">
                <Donut unit="people" data={h.by_employment_type.map((row, i) => ({ name: titleCase(row.type), value: row.count, color: PALETTE[i % PALETTE.length] }))} />
                <ul className="mt-2 space-y-1.5 text-[12.5px]">
                  {h.by_employment_type.map((row, i) => (
                    <li key={row.type} className="flex items-center gap-2 text-soft">
                      <span className="size-2 rounded-full" style={{ background: PALETTE[i % PALETTE.length] }} /> {t(titleCase(row.type))}
                      <span className="num ms-auto text-muted">{row.count}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
            <Card>
              <CardHeader title={t("Tenure distribution")} subtitle={t("Years since hire date")} />
              <div className="p-4">
                <BarSeries data={h.tenure_distribution} xKey="bucket" height={220} series={[{ key: "count", label: t("Employees"), color: "#a78bfa" }]} />
              </div>
            </Card>
            <Card>
              <CardHeader title={t("New hires")} subtitle={t("Hired in the last 90 days")} />
              {h.new_hires_90d.length === 0 ? <Empty title={t("No hires in the last 90 days")} /> : (
                <ul className="divide-y divide-line/60">
                  {h.new_hires_90d.map((n) => (
                    <li key={n.name} className="px-5 py-3 text-[13px]">
                      <div className="font-medium text-fg">{t(n.name)}</div>
                      <div className="text-[11px] text-muted">{n.job_title} · {n.department} · {n.hire_date}</div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
            <Card>
              <CardHeader title={t("Open expense claims")} subtitle={t("Submitted or approved, not yet paid")} />
              {h.open_expense_claims.length === 0 ? <Empty title={t("No open claims")} /> : (
                <ul className="divide-y divide-line/60">
                  {h.open_expense_claims.map((c) => (
                    <li key={c.employee} className="flex items-center justify-between px-5 py-3 text-[13px]">
                      <span className="text-soft">{c.employee} <span className="text-[11px] text-muted">· {c.count} {t("claim")}{c.count > 1 ? "s" : ""}</span></span>
                      <span className="num text-fg">{fullNumber(c.amount)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>

          <Notice tone="info" title={t("Personal data")}>
            {t("Employee records are shown to signed-in users only and are never sent anywhere except to the AI provider when an agent reads them for a task you start.")}
          </Notice>

          <Card>
            <div className="flex items-center justify-between gap-3 px-5 pt-4">
              <h2 className="text-[15px] font-semibold">{t("Records")}</h2>
              <Tabs value={tab} onChange={setTab} tabs={[{ id: "employees", label: t("Employees") }, { id: "expenses", label: t("Expense claims") }]} />
            </div>
            <OdooRecords resource={tab} />
          </Card>
        </div>
      )}
    </>
  );
}
