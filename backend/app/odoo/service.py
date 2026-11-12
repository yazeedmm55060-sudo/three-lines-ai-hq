"""Adapter selection plus the business summaries used by dashboards and agent tools."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from ..config import get_settings
from .base import OdooAdapter, OdooError
from .live import LiveOdooAdapter, parse_date
from .mock import MockOdooAdapter

_adapter: OdooAdapter | None = None
_mode_override: str | None = None


def current_mode() -> str:
    return _mode_override or get_settings().odoo_mode


def set_mode(mode: str | None) -> None:
    """Runtime switch (admin). None returns to the environment default."""
    global _mode_override, _adapter
    if mode not in (None, "mock", "live"):
        raise OdooError("Mode must be 'mock' or 'live'.", code="bad_mode")
    _mode_override = mode
    _adapter = None


def get_adapter() -> OdooAdapter:
    global _adapter
    if _adapter is None or _adapter.mode != current_mode():
        settings = get_settings()
        if current_mode() == "live":
            _adapter = LiveOdooAdapter(settings)
        else:
            _adapter = MockOdooAdapter(allow_write=settings.odoo_allow_write)
    return _adapter


def set_adapter(adapter: OdooAdapter | None) -> None:
    global _adapter
    _adapter = adapter


def source_label() -> str:
    return "odoo-mock (fictional demo data)" if current_mode() == "mock" else "odoo-live"


def _month(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def _last_months(today: date, n: int) -> list[str]:
    out, y, m = [], today.year, today.month
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def _num(v: Any) -> float:
    return float(v) if isinstance(v, (int, float)) else 0.0


async def finance_summary(months: int = 6) -> dict[str, Any]:
    adapter = get_adapter()
    today = date.today()
    invoices = await adapter.search("invoices", limit=500)
    expenses = await adapter.search("expenses", limit=500)
    labels = _last_months(today, months)
    revenue = dict.fromkeys(labels, 0.0)
    costs = dict.fromkeys(labels, 0.0)
    aging = {"current": 0.0, "1-30": 0.0, "31-60": 0.0, "61-90": 0.0, "90+": 0.0}
    receivable = payable = overdue_recv = overdue_pay = collected = 0.0
    by_customer: dict[str, float] = defaultdict(float)
    by_vendor: dict[str, float] = defaultdict(float)
    overdue_list = []
    for inv in invoices:
        if inv.get("state") != "posted":
            continue
        is_customer = inv.get("type") == "customer_invoice"
        is_vendor = inv.get("type") == "vendor_bill"
        d = parse_date(inv.get("date"))
        due = parse_date(inv.get("due_date"))
        untaxed, total, open_amt = _num(inv.get("amount_untaxed")), _num(inv.get("amount_total")), _num(inv.get("amount_due"))
        if d and _month(d) in revenue:
            if is_customer:
                revenue[_month(d)] += untaxed
            elif is_vendor:
                costs[_month(d)] += untaxed
        if is_customer:
            receivable += open_amt
            collected += total - open_amt
            by_customer[str(inv.get("partner"))] += total
            if open_amt > 0:
                days = (today - due).days if due else 0
                bucket = "current" if days <= 0 else "1-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"
                aging[bucket] += open_amt
                if days > 0:
                    overdue_recv += open_amt
                    overdue_list.append({"number": inv.get("number"), "partner": inv.get("partner"),
                                         "due_date": inv.get("due_date"), "days_overdue": days,
                                         "amount_due": round(open_amt, 2)})
        elif is_vendor:
            payable += open_amt
            by_vendor[str(inv.get("partner"))] += total
            if open_amt > 0 and due and due < today:
                overdue_pay += open_amt
    exp_by_cat: dict[str, float] = defaultdict(float)
    pending_exp = 0.0
    for e in expenses:
        if e.get("state") in ("refused",):
            continue
        exp_by_cat[str(e.get("category") or "Other")] += _num(e.get("amount"))
        if e.get("state") in ("submitted", "approved"):
            pending_exp += _num(e.get("amount"))
    overdue_list.sort(key=lambda r: r["days_overdue"], reverse=True)
    top = lambda d: [{"name": k, "amount": round(v, 2)} for k, v in sorted(d.items(), key=lambda kv: kv[1], reverse=True)[:5]]
    return {
        "source": source_label(),
        "currency": (invoices[0].get("currency") if invoices else None) or "SAR",
        "as_of": today.isoformat(),
        "receivables_open": round(receivable, 2),
        "receivables_overdue": round(overdue_recv, 2),
        "payables_open": round(payable, 2),
        "payables_overdue": round(overdue_pay, 2),
        "cash_collected": round(collected, 2),
        "pending_expense_claims": round(pending_exp, 2),
        "monthly": [{"month": m, "revenue": round(revenue[m], 2), "costs": round(costs[m], 2),
                     "margin": round(revenue[m] - costs[m], 2)} for m in labels],
        "receivables_aging": [{"bucket": k, "amount": round(v, 2)} for k, v in aging.items()],
        "expenses_by_category": [{"category": k, "amount": round(v, 2)} for k, v in sorted(exp_by_cat.items(), key=lambda kv: kv[1], reverse=True)],
        "top_customers": top(by_customer),
        "top_vendors": top(by_vendor),
        "overdue_invoices": overdue_list[:10],
        "invoice_count": len(invoices),
    }


async def hr_summary() -> dict[str, Any]:
    adapter = get_adapter()
    today = date.today()
    employees = await adapter.search("employees", limit=500)
    expenses = await adapter.search("expenses", limit=500)
    by_dept: dict[str, int] = defaultdict(int)
    by_type: dict[str, int] = defaultdict(int)
    tenures, new_hires = [], []
    for e in employees:
        by_dept[str(e.get("department") or "Unassigned")] += 1
        by_type[str(e.get("employment_type") or "unknown")] += 1
        hired = parse_date(e.get("hire_date"))
        if hired:
            tenures.append((today - hired).days / 365.25)
            if (today - hired).days <= 90:
                new_hires.append({"name": e.get("name"), "department": e.get("department"),
                                  "job_title": e.get("job_title"), "hire_date": e.get("hire_date")})
    claims: dict[str, dict[str, float]] = defaultdict(lambda: {"count": 0, "amount": 0.0})
    for x in expenses:
        if x.get("state") in ("submitted", "approved"):
            c = claims[str(x.get("employee"))]
            c["count"] += 1
            c["amount"] += _num(x.get("amount"))
    buckets = {"<1y": 0, "1-3y": 0, "3-5y": 0, "5y+": 0}
    for t in tenures:
        buckets["<1y" if t < 1 else "1-3y" if t < 3 else "3-5y" if t < 5 else "5y+"] += 1
    return {
        "source": source_label(),
        "as_of": today.isoformat(),
        "headcount": len(employees),
        "by_department": [{"department": k, "count": v} for k, v in sorted(by_dept.items(), key=lambda kv: kv[1], reverse=True)],
        "by_employment_type": [{"type": k, "count": v} for k, v in by_type.items()],
        "average_tenure_years": round(sum(tenures) / len(tenures), 1) if tenures else None,
        "tenure_distribution": [{"bucket": k, "count": v} for k, v in buckets.items()],
        "new_hires_90d": new_hires,
        "open_expense_claims": [{"employee": k, "count": int(v["count"]), "amount": round(v["amount"], 2)}
                                for k, v in sorted(claims.items(), key=lambda kv: kv[1]["amount"], reverse=True)[:8]],
    }


async def operations_summary() -> dict[str, Any]:
    adapter = get_adapter()
    today = date.today()
    projects = await adapter.search("projects", limit=500)
    pos = await adapter.search("purchase_orders", limit=500)
    sos = await adapter.search("sales_orders", limit=500)
    by_stage: dict[str, int] = defaultdict(int)
    at_risk = []
    for p in projects:
        stage = str(p.get("stage") or "Unknown")
        by_stage[stage] += 1
        deadline = parse_date(p.get("deadline"))
        budget, spent = p.get("budget"), p.get("spent")
        reasons = []
        if deadline and deadline < today and stage.lower() != "done":
            reasons.append(f"deadline passed {(today - deadline).days} days ago")
        if isinstance(budget, (int, float)) and isinstance(spent, (int, float)) and budget and spent > budget:
            reasons.append(f"spent {spent / budget:.0%} of budget")
        if reasons:
            at_risk.append({"name": p.get("name"), "manager": p.get("manager"), "stage": stage,
                            "deadline": p.get("deadline"), "reasons": reasons})
    open_po = [p for p in pos if p.get("state") in ("sent", "purchase")]
    late_po = []
    for p in open_po:
        exp = parse_date(p.get("expected_date"))
        if exp and exp < today:
            late_po.append({"number": p.get("number"), "vendor": p.get("vendor"),
                            "expected_date": p.get("expected_date"), "days_late": (today - exp).days,
                            "amount_total": p.get("amount_total")})
    late_po.sort(key=lambda r: r["days_late"], reverse=True)
    open_so = [s for s in sos if s.get("state") in ("sent", "sale")]
    labels = _last_months(today, 6)
    so_month = dict.fromkeys(labels, 0.0)
    po_month = dict.fromkeys(labels, 0.0)
    for s in sos:
        d = parse_date(s.get("date"))
        if d and _month(d) in so_month and s.get("state") not in ("cancel", "draft"):
            so_month[_month(d)] += _num(s.get("amount_total"))
    for p in pos:
        d = parse_date(p.get("date"))
        if d and _month(d) in po_month and p.get("state") not in ("cancel", "draft"):
            po_month[_month(d)] += _num(p.get("amount_total"))
    return {
        "source": source_label(),
        "as_of": today.isoformat(),
        "project_count": len(projects),
        "projects_by_stage": [{"stage": k, "count": v} for k, v in by_stage.items()],
        "projects_at_risk": at_risk,
        "projects": [{"name": p.get("name"), "stage": p.get("stage"), "progress": p.get("progress"),
                      "deadline": p.get("deadline"), "manager": p.get("manager"),
                      "budget": p.get("budget"), "spent": p.get("spent")} for p in projects],
        "open_purchase_orders": {"count": len(open_po), "value": round(sum(_num(p.get("amount_total")) for p in open_po), 2)},
        "late_purchase_orders": late_po[:10],
        "open_sales_orders": {"count": len(open_so), "value": round(sum(_num(s.get("amount_total")) for s in open_so), 2)},
        "monthly_orders": [{"month": m, "sales": round(so_month[m], 2), "purchases": round(po_month[m], 2)} for m in labels],
    }


async def within_days(resource: str, days: int) -> list[dict[str, Any]]:
    today = date.today()
    return await get_adapter().search(resource, date_from=today - timedelta(days=days), date_to=today, limit=200)
