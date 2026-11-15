from __future__ import annotations

import asyncio
from datetime import date

import pytest
from pydantic import SecretStr

from app.config import get_settings
from app.odoo.base import RESOURCES, OdooError, validate_write
from app.odoo.live import LiveOdooAdapter, _m2o
from app.odoo.mock import MockOdooAdapter, build_demo_data


def run(coro):
    return asyncio.run(coro)


def test_demo_data_is_deterministic_and_covers_all_resources():
    a, b = build_demo_data(date(2026, 11, 12)), build_demo_data(date(2026, 11, 12))
    assert a == b
    assert set(a) == set(RESOURCES)
    for key, rows in a.items():
        assert rows, key
        assert all("id" in r for r in rows)


def test_mock_search_filters():
    adapter = MockOdooAdapter(today=date(2026, 11, 12))
    posted = run(adapter.search("invoices", state="posted", limit=200))
    assert posted and all(r["state"] == "posted" for r in posted)
    partner = posted[0]["partner"]
    hits = run(adapter.search("invoices", search=partner.split()[0], limit=200))
    assert hits and all(partner.split()[0].lower() in str(r).lower() for r in hits)
    ranged = run(adapter.search("invoices", date_from=date(2026, 10, 1), date_to=date(2026, 10, 31), limit=200))
    assert all("2026-10-01" <= r["date"] <= "2026-10-31" for r in ranged)
    assert len(run(adapter.search("employees", limit=5))) == 5
    with pytest.raises(OdooError):
        run(adapter.search("payroll"))


def test_write_guards():
    with pytest.raises(OdooError, match="not writable"):
        validate_write("invoices", "update", 1000, {"amount_total": 1})
    with pytest.raises(OdooError, match="record id"):
        validate_write("invoices", "update", None, {"due_date": "2026-12-01"})
    with pytest.raises(OdooError, match="Operation"):
        validate_write("invoices", "delete", 1, {"due_date": "2026-12-01"})
    read_only = MockOdooAdapter(allow_write=False)
    with pytest.raises(OdooError, match="disabled"):
        run(read_only.write("invoices", "update", 1000, {"due_date": "2026-12-01"}))
    writable = MockOdooAdapter(allow_write=True)
    result = run(writable.write("invoices", "update", 1000, {"due_date": "2026-12-01"}))
    assert result["operation"] == "update"
    row = next(r for r in run(writable.search("invoices", limit=200)) if r["id"] == 1000)
    assert row["due_date"] == "2026-12-01"


def test_finance_summary_is_internally_consistent(client):
    s = client.get("/api/finance/summary").json()
    assert "demo" in s["source"]
    aging_total = round(sum(b["amount"] for b in s["receivables_aging"]), 2)
    assert abs(aging_total - s["receivables_open"]) < 0.05
    assert s["receivables_overdue"] <= s["receivables_open"]
    assert len(s["monthly"]) == 6
    for m in s["monthly"]:
        assert abs(m["revenue"] - m["costs"] - m["margin"]) < 0.05
    # Cross-check against the raw records the API serves.
    invoices = client.get("/api/odoo/invoices?limit=200").json()["records"]
    expected = round(sum(i["amount_due"] for i in invoices if i["type"] == "customer_invoice" and i["state"] == "posted"), 2)
    assert abs(expected - s["receivables_open"]) < 0.05


def test_hr_and_operations_summaries(client):
    hr = client.get("/api/hr/summary").json()
    assert hr["headcount"] == sum(d["count"] for d in hr["by_department"]) == 24
    assert sum(b["count"] for b in hr["tenure_distribution"]) == 24
    ops = client.get("/api/operations/summary").json()
    assert ops["project_count"] == sum(s["count"] for s in ops["projects_by_stage"])
    assert all(p["days_late"] > 0 for p in ops["late_purchase_orders"])


def test_odoo_status_never_returns_connection_secrets(client):
    s = get_settings()
    s.odoo_url, s.odoo_db, s.odoo_username = "https://erp.internal.example", "prod", "svc-user"
    s.odoo_api_key = SecretStr("odoo-secret-key-value")
    try:
        body = client.get("/api/odoo/status").text
        assert "odoo-secret-key-value" not in body and "svc-user" not in body and "erp.internal.example" not in body
        status = client.get("/api/odoo/status").json()
        assert status["mode"] == "mock" and status["connected"] is True
        assert status["live_settings_present"] == {"ODOO_URL": True, "ODOO_DB": True, "ODOO_USERNAME": True, "ODOO_API_KEY": True}
        assert len(status["resources"]) == 8 and all(r["count"] for r in status["resources"])
    finally:
        s.odoo_url = s.odoo_db = s.odoo_username = ""
        s.odoo_api_key = None


def test_live_mode_refused_without_configuration(client):
    r = client.post("/api/odoo/mode", json={"mode": "live"})
    assert r.status_code == 422
    assert client.get("/api/odoo/unknown").status_code == 404


def test_live_adapter_config_validation_and_domain():
    s = get_settings().model_copy()
    s.odoo_url = "ftp://bad"
    with pytest.raises(OdooError, match="http"):
        LiveOdooAdapter(s)
    s.odoo_url, s.odoo_db, s.odoo_username = "https://odoo.example", "db", "user"
    s.odoo_api_key = None
    with pytest.raises(OdooError, match="ODOO_API_KEY"):
        LiveOdooAdapter(s)
    s.odoo_api_key = SecretStr("k")
    adapter = LiveOdooAdapter(s)
    spec = RESOURCES["invoices"]
    domain = adapter._domain(spec, "ACME", "posted", date(2026, 1, 1), date(2026, 1, 31))
    assert ["move_type", "in", ["out_invoice", "in_invoice", "out_refund", "in_refund"]] in domain
    assert domain.count("|") == len(spec.search_fields) - 1
    assert ["state", "=", "posted"] in domain and ["invoice_date", ">=", "2026-01-01"] in domain
    row = adapter._normalise(spec, {"id": 7, "name": "INV/1", "move_type": "out_invoice", "partner_id": [3, "ACME"],
                                    "currency_id": [1, "SAR"], "amount_residual": 10.0, "state": "posted",
                                    "invoice_date": False})
    assert row == {"id": 7, "number": "INV/1", "type": "customer_invoice", "partner": "ACME", "date": None,
                   "due_date": None, "amount_untaxed": None, "amount_tax": None, "amount_total": None,
                   "amount_due": 10.0, "currency": "SAR", "state": "posted", "payment_state": None}
    assert _m2o(False) is None and _m2o([5, "X"]) == "X"


def test_live_adapter_unreachable_server_reports_cleanly():
    s = get_settings().model_copy()
    s.odoo_url, s.odoo_db, s.odoo_username = "http://127.0.0.1:9", "db", "user"
    s.odoo_api_key = SecretStr("secret-value")
    s.odoo_timeout_s = 2
    info = run(LiveOdooAdapter(s).info())
    assert info["connected"] is False
    assert "secret-value" not in str(info)


def test_demo_search_uses_the_same_fields_as_live():
    """Searching a manager's name must not return the people who report to them."""
    adapter = MockOdooAdapter(today=date(2026, 11, 12))
    everyone = run(adapter.search("employees", limit=200))
    manager = next(e for e in everyone if e["manager"])["manager"]
    hits = run(adapter.search("employees", search=manager.split()[0], limit=200))
    assert hits and all(manager.split()[0].lower() in h["name"].lower() for h in hits)
    invoices = run(adapter.search("invoices", limit=200))
    by_number = run(adapter.search("invoices", search=invoices[0]["number"], limit=200))
    assert [r["id"] for r in by_number] == [invoices[0]["id"]]
    by_partner = run(adapter.search("invoices", search=invoices[0]["partner"], limit=200))
    assert by_partner and all(r["partner"] == invoices[0]["partner"] for r in by_partner)
    assert run(adapter.search("invoices", search="posted", limit=200)) == []  # state is not a search field


def test_empty_search_explains_why_instead_of_returning_nothing():
    """An agent that guessed state='open' (no such invoice state) is told which states exist."""
    from app.agents.tools import OdooSearchArgs, _empty_result_hint

    adapter = MockOdooAdapter(today=date(2026, 1, 15))
    hint = run(_empty_result_hint(adapter, OdooSearchArgs(resource="invoices", search="Najd", state="open")))
    assert "state 'open'" in hint and "posted" in hint and "payment_state" in hint
    hint = run(_empty_result_hint(adapter, OdooSearchArgs(resource="customers", search="نجد")))
    assert "English" in hint
