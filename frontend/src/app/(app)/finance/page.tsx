"use client";

import { Banknote, CircleAlert, HandCoins, Receipt } from "lucide-react";
import { useState } from "react";
import { AskAgent, OdooRecords, SourceBadge } from "@/components/business";
import { AreaTrend, BarSeries, Donut, PALETTE } from "@/components/lazy";
import { Bar, Card, CardHeader, Empty, ErrorBox, Loading, PageHeader, Stat, Tabs } from "@/components/ui";
import { fullNumber, money, percent } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface Finance {
  source: string;
  currency: string;
  as_of: string;
  receivables_open: number;
  receivables_overdue: number;
  payables_open: number;
  payables_overdue: number;
  cash_collected: number;
  pending_expense_claims: number;
  monthly: { month: string; revenue: number; costs: number; margin: number }[];
  receivables_aging: { bucket: string; amount: number }[];
  expenses_by_category: { category: string; amount: number }[];
  top_customers: { name: string; amount: number }[];
  top_vendors: { name: string; amount: number }[];
  overdue_invoices: { number: string; partner: string; due_date: string; days_overdue: number; amount_due: number }[];
  invoice_count: number;
}

export default function FinancePage() {
  const fin = useApi<Finance>("/api/finance/summary");
  const [tab, setTab] = useState<"invoices" | "expenses" | "sales_orders" | "purchase_orders">("invoices");
  const f = fin.data;
  const cur = f?.currency ?? "SAR";
  const maxCustomer = Math.max(1, ...(f?.top_customers.map((c) => c.amount) ?? [1]));
  const maxVendor = Math.max(1, ...(f?.top_vendors.map((c) => c.amount) ?? [1]));

  return (
    <>
      <PageHeader
        title="Financial Intelligence"
        description="Receivables, payables, margins and expenses computed from Odoo invoices and expense claims."
        actions={
          <>
            <SourceBadge source={f?.source} />
            <AskAgent agent="finance" label="Ask the Finance agent" prompt="Review our receivables: which overdue invoices matter most, and what should we do about them?" />
          </>
        }
      />
      {fin.error && <ErrorBox message={fin.error} onRetry={fin.reload} />}
      {!f && fin.loading && <Loading />}
      {f && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
            <Stat label="Open receivables" value={money(f.receivables_open, cur)} sub={`${percent(f.receivables_overdue, f.receivables_open)}% overdue`} icon={<HandCoins className="size-4" />} tone="ok" />
            <Stat label="Overdue receivables" value={money(f.receivables_overdue, cur)} sub={`${f.overdue_invoices.length} largest listed below`} icon={<CircleAlert className="size-4" />} tone={f.receivables_overdue > 0 ? "bad" : "muted"} />
            <Stat label="Open payables" value={money(f.payables_open, cur)} sub={`${money(f.payables_overdue, cur)} past due`} icon={<Receipt className="size-4" />} tone="warn" />
            <Stat label="Cash collected" value={money(f.cash_collected, cur)} sub={`${money(f.pending_expense_claims, cur)} in open expense claims`} icon={<Banknote className="size-4" />} />
          </div>

          <div className="grid gap-5 xl:grid-cols-3">
            <Card className="xl:col-span-2">
              <CardHeader title="Revenue, costs and margin" subtitle={`Posted documents by month · untaxed · as of ${f.as_of}`} />
              <div className="p-4">
                <AreaTrend
                  data={f.monthly}
                  xKey="month"
                  unit={cur}
                  height={280}
                  series={[
                    { key: "revenue", label: "Revenue", color: "#34d399" },
                    { key: "costs", label: "Costs", color: "#7c8cff" },
                    { key: "margin", label: "Margin", color: "#38d6ee" },
                  ]}
                />
              </div>
            </Card>
            <Card>
              <CardHeader title="Receivables aging" subtitle="Open customer invoices by days overdue" />
              <div className="p-4">
                <BarSeries data={f.receivables_aging} xKey="bucket" unit={cur} height={280} series={[{ key: "amount", label: "Open amount", color: "#fbbf24" }]} />
              </div>
            </Card>
          </div>

          <div className="grid gap-5 xl:grid-cols-3">
            <Card>
              <CardHeader title="Expenses by category" subtitle="Claims, excluding refused" />
              <div className="p-4">
                {f.expenses_by_category.length === 0 ? <Empty title="No expense claims" /> : (
                  <>
                    <Donut unit={cur} data={f.expenses_by_category.map((e, i) => ({ name: e.category, value: e.amount, color: PALETTE[i % PALETTE.length] }))} />
                    <ul className="mt-2 space-y-1.5 text-[12.5px]">
                      {f.expenses_by_category.map((e, i) => (
                        <li key={e.category} className="flex items-center gap-2 text-soft">
                          <span className="size-2 rounded-full" style={{ background: PALETTE[i % PALETTE.length] }} /> {e.category}
                          <span className="num ml-auto text-muted">{fullNumber(e.amount)}</span>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </div>
            </Card>
            <Ranked title="Top customers" subtitle="By posted invoice total" rows={f.top_customers} max={maxCustomer} color="#34d399" cur={cur} />
            <Ranked title="Top vendors" subtitle="By posted bill total" rows={f.top_vendors} max={maxVendor} color="#7c8cff" cur={cur} />
          </div>

          <Card>
            <CardHeader title="Most overdue customer invoices" subtitle="Posted, unpaid and past the due date" />
            {f.overdue_invoices.length === 0 ? <Empty title="No overdue invoices" /> : (
              <div className="overflow-x-auto">
                <table className="tbl">
                  <thead><tr><th>Invoice</th><th>Customer</th><th>Due date</th><th>Days overdue</th><th>Open amount</th></tr></thead>
                  <tbody>
                    {f.overdue_invoices.map((i) => (
                      <tr key={i.number}>
                        <td className="font-mono text-[12px] text-fg">{i.number}</td>
                        <td>{i.partner}</td>
                        <td className="num">{i.due_date}</td>
                        <td className="num text-bad">{i.days_overdue}</td>
                        <td className="num">{fullNumber(i.amount_due)} <span className="text-[11px] text-muted">{cur}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card>
            <div className="flex items-center justify-between gap-3 px-5 pt-4">
              <h2 className="text-[15px] font-semibold">Records</h2>
              <Tabs value={tab} onChange={setTab} tabs={[{ id: "invoices", label: "Invoices" }, { id: "expenses", label: "Expenses" }, { id: "sales_orders", label: "Sales orders" }, { id: "purchase_orders", label: "Purchase orders" }]} />
            </div>
            <OdooRecords resource={tab} />
          </Card>
        </div>
      )}
    </>
  );
}

function Ranked({ title, subtitle, rows, max, color, cur }: { title: string; subtitle: string; rows: { name: string; amount: number }[]; max: number; color: string; cur: string }) {
  return (
    <Card>
      <CardHeader title={title} subtitle={subtitle} />
      <div className="space-y-3.5 p-5">
        {rows.length === 0 && <Empty title="No data" />}
        {rows.map((r) => (
          <div key={r.name}>
            <div className="mb-1 flex items-baseline justify-between gap-3 text-[12.5px]">
              <span className="truncate text-soft">{r.name}</span>
              <span className="num shrink-0 text-muted">{money(r.amount, cur)}</span>
            </div>
            <Bar value={r.amount} max={max} color={color} />
          </div>
        ))}
      </div>
    </Card>
  );
}
