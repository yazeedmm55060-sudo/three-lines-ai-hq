"""Demo-mode Odoo adapter. All data is fictional and generated from a fixed seed, with
dates placed relative to today so the dashboards stay meaningful."""
from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any

from .base import OdooAdapter, get_spec, validate_write

DEPARTMENTS = ["Finance", "Human Resources", "Legal", "Operations", "Supply Chain", "Engineering", "Sales"]
FIRST = ["Faisal", "Noura", "Omar", "Layla", "Khalid", "Sara", "Yousef", "Huda", "Tariq", "Reem",
         "Majed", "Dana", "Salman", "Abeer", "Nasser", "Lina", "Hamad", "Maha", "Ziyad", "Rana",
         "Badr", "Jood", "Sami", "Wafa"]
LAST = ["Al-Harbi", "Al-Qahtani", "Al-Otaibi", "Al-Dossari", "Al-Shehri", "Al-Zahrani", "Al-Mutairi",
        "Al-Ghamdi", "Al-Anazi", "Al-Subaie"]
TITLES = {
    "Finance": ["Accountant", "Financial Analyst", "Finance Manager"],
    "Human Resources": ["HR Specialist", "Recruiter", "HR Manager"],
    "Legal": ["Legal Counsel", "Contracts Specialist"],
    "Operations": ["Operations Coordinator", "Operations Manager", "Planner"],
    "Supply Chain": ["Buyer", "Logistics Officer", "Warehouse Supervisor"],
    "Engineering": ["Maintenance Engineer", "Quality Engineer", "Technician"],
    "Sales": ["Account Manager", "Sales Executive"],
}
CUSTOMERS = ["Najd Aviation Services", "Red Sea Logistics", "Gulf Rotor Maintenance", "Eastern Fleet Support",
             "Hijaz Technical Co.", "Desert Wing Holdings", "Tuwaiq Industrial Group", "Arabian Aero Parts",
             "Peninsula Defense Supply", "Asir Engineering Works"]
VENDORS = ["Orion Components Ltd", "Falcon Tooling Supplies", "Meridian Freight", "Atlas Calibration Lab",
           "Summit Industrial Gases", "Vector Avionics Trading", "Delta Packaging", "Pioneer IT Solutions",
           "Crescent Facilities Mgmt", "Harbor Safety Equipment"]
CITIES = ["Riyadh", "Jeddah", "Dammam", "Khobar", "Tabuk", "Abha"]
EXPENSE_CATEGORIES = ["Travel", "Accommodation", "Meals", "Training", "Office supplies", "Fuel"]
PROJECTS = ["Hangar 2 tooling upgrade", "Spare parts warehouse relocation", "ERP rollout phase 2",
            "Quality system re-certification", "Ground support equipment overhaul", "Vendor consolidation",
            "Calibration lab expansion", "Customer portal launch"]
STAGES = ["Planning", "In progress", "In progress", "On hold", "Closing", "Done"]


def _slug(name: str) -> str:
    return "".join(c.lower() if c.isalnum() else "." for c in name).strip(".").replace("..", ".")


def build_demo_data(today: date | None = None) -> dict[str, list[dict[str, Any]]]:
    today = today or date.today()
    rng = random.Random(20261112)
    data: dict[str, list[dict[str, Any]]] = {}

    employees = []
    managers: dict[str, str] = {}
    for i in range(24):
        dept = DEPARTMENTS[i % len(DEPARTMENTS)]
        name = f"{FIRST[i]} {LAST[i % len(LAST)]}"
        is_manager = dept not in managers
        if is_manager:
            managers[dept] = name
        title = TITLES[dept][-1] if is_manager else rng.choice(TITLES[dept][:-1] or TITLES[dept])
        employees.append(
            {
                "id": 100 + i,
                "name": name,
                "job_title": title,
                "department": dept,
                "manager": None if is_manager else managers[dept],
                "work_email": f"{_slug(name)}@example.com",
                "hire_date": (today - timedelta(days=rng.randint(20, 2600))).isoformat(),
                "employment_type": rng.choice(["employee", "employee", "employee", "contractor"]),
                "status": "active",
            }
        )
    data["employees"] = employees

    data["customers"] = [
        {
            "id": 200 + i,
            "name": n,
            "city": CITIES[i % len(CITIES)],
            "country": "Saudi Arabia",
            "email": f"accounts@{_slug(n)}.example",
            "phone": f"+966 11 555 {1000 + i * 37:04d}",
            "category": rng.choice(["Aviation", "Defense", "Industrial", "Logistics"]),
            "total_invoiced": 0.0,
        }
        for i, n in enumerate(CUSTOMERS)
    ]
    data["vendors"] = [
        {
            "id": 300 + i,
            "name": n,
            "city": CITIES[(i + 2) % len(CITIES)],
            "country": rng.choice(["Saudi Arabia", "United Arab Emirates", "Germany", "United Kingdom"]),
            "email": f"sales@{_slug(n)}.example",
            "phone": f"+966 12 555 {2000 + i * 41:04d}",
            "category": rng.choice(["Components", "Services", "Logistics", "Tooling"]),
        }
        for i, n in enumerate(VENDORS)
    ]

    invoices = []
    for i in range(44):
        is_customer = i % 5 != 0 and i % 3 != 0 or i % 7 == 0
        partner = rng.choice(CUSTOMERS if is_customer else VENDORS)
        inv_date = today - timedelta(days=rng.randint(1, 170))
        due = inv_date + timedelta(days=rng.choice([15, 30, 30, 45, 60]))
        untaxed = round(rng.uniform(8_000, 240_000) if is_customer else rng.uniform(3_000, 120_000), 2)
        tax = round(untaxed * 0.15, 2)
        total = round(untaxed + tax, 2)
        roll = rng.random()
        if roll < 0.08:
            state, pay, due_amt = "draft", "not_paid", total
        elif roll < 0.55:
            state, pay, due_amt = "posted", "paid", 0.0
        elif roll < 0.68:
            state, pay, due_amt = "posted", "partial", round(total * rng.uniform(0.3, 0.7), 2)
        else:
            state, pay, due_amt = "posted", "not_paid", total
        prefix = "INV" if is_customer else "BILL"
        invoices.append(
            {
                "id": 1000 + i,
                "number": f"{prefix}/{inv_date.year}/{i + 1:04d}",
                "type": "customer_invoice" if is_customer else "vendor_bill",
                "partner": partner,
                "date": inv_date.isoformat(),
                "due_date": due.isoformat(),
                "amount_untaxed": untaxed,
                "amount_tax": tax,
                "amount_total": total,
                "amount_due": due_amt,
                "currency": "SAR",
                "state": state,
                "payment_state": pay,
            }
        )
    invoices.sort(key=lambda r: r["date"], reverse=True)
    data["invoices"] = invoices
    for c in data["customers"]:
        c["total_invoiced"] = round(
            sum(
                r["amount_total"]
                for r in invoices
                if r["partner"] == c["name"] and r["type"] == "customer_invoice" and r["state"] == "posted"
            ),
            2,
        )

    expenses = []
    for i in range(32):
        emp = rng.choice(employees)
        d = today - timedelta(days=rng.randint(1, 120))
        cat = rng.choice(EXPENSE_CATEGORIES)
        expenses.append(
            {
                "id": 2000 + i,
                "employee": emp["name"],
                "description": f"{cat} — {rng.choice(CITIES)} site visit" if cat in ("Travel", "Accommodation", "Fuel")
                else f"{cat} claim",
                "category": cat,
                "date": d.isoformat(),
                "amount": round(rng.uniform(120, 9_500), 2),
                "currency": "SAR",
                "state": rng.choice(["draft", "submitted", "submitted", "approved", "paid", "paid", "refused"]),
            }
        )
    expenses.sort(key=lambda r: r["date"], reverse=True)
    data["expenses"] = expenses

    projects = []
    for i, name in enumerate(PROJECTS):
        start = today - timedelta(days=rng.randint(30, 300))
        deadline = start + timedelta(days=rng.randint(90, 360))
        stage = STAGES[i % len(STAGES)]
        budget = round(rng.uniform(150_000, 1_800_000), -3)
        progress = 100 if stage == "Done" else rng.randint(10, 90)
        spent = round(budget * (progress / 100) * rng.uniform(0.8, 1.35), -2)
        projects.append(
            {
                "id": 3000 + i,
                "name": name,
                "customer": rng.choice(CUSTOMERS) if i % 3 == 0 else None,
                "manager": rng.choice(employees)["name"],
                "start_date": start.isoformat(),
                "deadline": deadline.isoformat(),
                "stage": stage,
                "progress": progress,
                "budget": budget,
                "spent": spent,
                "currency": "SAR",
            }
        )
    data["projects"] = projects

    sales = []
    for i in range(22):
        d = today - timedelta(days=rng.randint(1, 160))
        sales.append(
            {
                "id": 4000 + i,
                "number": f"SO{d.year % 100}{i + 1:04d}",
                "customer": rng.choice(CUSTOMERS),
                "date": d.isoformat(),
                "amount_total": round(rng.uniform(15_000, 420_000), 2),
                "currency": "SAR",
                "state": rng.choice(["draft", "sent", "sale", "sale", "sale", "done", "cancel"]),
            }
        )
    sales.sort(key=lambda r: r["date"], reverse=True)
    data["sales_orders"] = sales

    purchases = []
    for i in range(22):
        d = today - timedelta(days=rng.randint(1, 140))
        purchases.append(
            {
                "id": 5000 + i,
                "number": f"PO{d.year % 100}{i + 1:04d}",
                "vendor": rng.choice(VENDORS),
                "date": d.isoformat(),
                "expected_date": (d + timedelta(days=rng.randint(7, 75))).isoformat(),
                "amount_total": round(rng.uniform(4_000, 260_000), 2),
                "currency": "SAR",
                "state": rng.choice(["draft", "sent", "purchase", "purchase", "purchase", "done", "cancel"]),
            }
        )
    purchases.sort(key=lambda r: r["date"], reverse=True)
    data["purchase_orders"] = purchases
    return data


class MockOdooAdapter(OdooAdapter):
    mode = "mock"

    def __init__(self, *, allow_write: bool = False, today: date | None = None) -> None:
        self._data = build_demo_data(today)
        self._allow_write = allow_write

    async def info(self) -> dict[str, Any]:
        return {
            "mode": "mock",
            "connected": True,
            "server_version": "demo",
            "protocol": "in-memory",
            "writes_enabled": self._allow_write,
            "note": "Demo mode: every record is fictional sample data, not read from an Odoo server.",
        }

    async def search(self, resource, *, search=None, state=None, date_from=None, date_to=None,
                     limit=50, offset=0):
        spec = get_spec(resource)
        rows = self._data[resource]
        if search:
            # Same fields as the live adapter's ilike domain, so demo and live behave alike.
            odoo_to_normal = {odoo: name for name, odoo in spec.fields.items()}
            keys = [odoo_to_normal[f] for f in spec.search_fields if f in odoo_to_normal]
            needle = search.strip().lower()
            rows = [r for r in rows if any(needle in str(r.get(k) or "").lower() for k in keys)]
        if state and spec.state_field:
            rows = [r for r in rows if r.get("state") == state]
        date_key = {"invoices": "date", "expenses": "date", "projects": "start_date",
                    "sales_orders": "date", "purchase_orders": "date"}.get(resource)
        if date_key and (date_from or date_to):
            lo = date_from.isoformat() if date_from else "0000"
            hi = date_to.isoformat() if date_to else "9999"
            rows = [r for r in rows if r.get(date_key) and lo <= r[date_key] <= hi]
        return [dict(r) for r in rows[offset : offset + limit]]

    async def count(self, resource: str) -> int:
        get_spec(resource)
        return len(self._data[resource])

    async def write(self, resource, operation, record_id, values):
        validate_write(resource, operation, record_id, values)
        if not self._allow_write:
            from .base import OdooError

            raise OdooError("Odoo writes are disabled (ODOO_ALLOW_WRITE=false).", code="writes_disabled")
        rows = self._data[resource]
        if operation == "create":
            new_id = max((r["id"] for r in rows), default=0) + 1
            row = {"id": new_id, **values}
            rows.insert(0, row)
            return {"id": new_id, "operation": "create", "demo": True}
        for r in rows:
            if r["id"] == record_id:
                r.update(values)
                return {"id": record_id, "operation": "update", "demo": True}
        from .base import OdooError

        raise OdooError(f"No {resource} record with id {record_id}.", code="not_found")
