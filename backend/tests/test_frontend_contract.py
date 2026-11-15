"""Contract between the interface and the API.

Every endpoint the Next.js pages call is exercised here with real ids, and the fields
each page reads are asserted. A source scan fails the suite when the frontend starts
calling an endpoint this file does not cover, or one the backend does not serve."""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from .conftest import call, say, start_request, wait_for_workflow
from .test_documents import HashEmbedder

FRONTEND_SRC = Path(__file__).resolve().parents[2] / "frontend" / "src"

# Normalised path -> HTTP methods the UI uses. `{}` is a path parameter.
UI_ENDPOINTS: dict[str, set[str]] = {
    "/api/auth/setup-status": {"GET"},
    "/api/auth/setup": {"POST"},
    "/api/auth/login": {"POST"},
    "/api/auth/logout": {"POST"},
    "/api/auth/me": {"GET"},
    "/api/auth/change-password": {"POST"},
    "/api/dashboard": {"GET"},
    "/api/status": {"GET"},
    "/api/agents": {"GET"},
    "/api/agents/options": {"GET"},
    "/api/agents/{}": {"GET", "PATCH"},
    "/api/agents/{}/activity": {"GET"},
    "/api/conversations": {"GET", "POST"},
    "/api/conversations/{}": {"GET", "DELETE"},
    "/api/conversations/{}/messages": {"POST"},
    "/api/workflows": {"GET"},
    "/api/workflows/{}": {"GET"},
    "/api/workflows/{}/cancel": {"POST"},
    "/api/tasks": {"GET"},
    "/api/tasks/{}": {"GET"},
    "/api/network": {"GET"},
    "/api/documents": {"GET", "POST"},
    "/api/documents/search": {"POST"},
    "/api/documents/{}": {"GET", "DELETE"},
    "/api/documents/{}/reprocess": {"POST"},
    "/api/finance/summary": {"GET"},
    "/api/hr/summary": {"GET"},
    "/api/operations/summary": {"GET"},
    "/api/odoo/status": {"GET"},
    "/api/odoo/mode": {"POST"},
    "/api/odoo/test": {"POST"},
    "/api/odoo/{}": {"GET"},
    "/api/approvals": {"GET"},
    "/api/approvals/{}/approve": {"POST"},
    "/api/approvals/{}/reject": {"POST"},
    "/api/reports": {"GET"},
    "/api/reports/{}": {"GET", "DELETE"},
    "/api/reports/{}/download": {"GET"},
    "/api/settings": {"GET"},
    "/api/settings/providers/{}/test": {"POST"},
    "/api/users": {"GET", "POST"},
    "/api/users/{}": {"PATCH"},
    "/api/audit": {"GET"},
}


def _frontend_paths() -> set[str]:
    found: set[str] = set()
    for f in FRONTEND_SRC.rglob("*.ts*"):
        for raw in re.findall(r"/api/[A-Za-z0-9_/${}.\-]*", f.read_text(encoding="utf-8")):
            path = re.sub(r"\$\{[^}]*\}", "{}", raw)
            path = re.sub(r"\$\{.*$", "", path)  # an unterminated ${…} is a query-string expression
            path = re.sub(r"\{\}$", "{}", path).rstrip("./")
            path = re.sub(r"/(legal)/activity$", "/{}/activity", path)  # literal agent key
            path = re.sub(r"\{\}\{\}", "{}", path)
            if path.endswith(".py") or path in ("/api/auth", "/api/auth/"):
                continue
            path = path.replace("{resource}", "{}")
            found.add(path)
    return found


def _served(client) -> dict[str, set[str]]:
    """Path -> methods, from the live OpenAPI schema (what the running app actually serves)."""
    paths = client.get("/openapi.json").json()["paths"]
    return {re.sub(r"\{[^}]+\}", "{}", p): {m.upper() for m in ops} for p, ops in paths.items()}


def test_every_frontend_call_is_covered_here_and_served_by_the_backend(client):
    ui = _frontend_paths()
    # The approval page builds `/{id}/${action}` with action = approve | reject.
    if "/api/approvals/{}/{}" in ui:
        ui = (ui - {"/api/approvals/{}/{}"}) | {"/api/approvals/{}/approve", "/api/approvals/{}/reject"}
    missing_here = sorted(ui - set(UI_ENDPOINTS))
    assert not missing_here, f"frontend calls endpoints this contract test does not cover: {missing_here}"
    served = _served(client)
    not_served = sorted(set(UI_ENDPOINTS) - set(served))
    assert not not_served, f"frontend calls endpoints the backend does not serve: {not_served}"
    wrong_method = {p: sorted(m - served[p]) for p, m in UI_ENDPOINTS.items() if not m <= served[p]}
    assert not wrong_method, f"methods the backend does not accept: {wrong_method}"
    assert len(ui) >= 35  # the scan really found the calls


@pytest.fixture(scope="module")
def seeded(client):
    """One real workflow with delegation and an approval, one document, one report."""
    from app.documents import embeddings
    from app.providers import registry

    from .conftest import ScriptedProvider

    embeddings.set_embedder(HashEmbedder())

    def handler(chat):
        if "submit_plan" in chat.tool_names:
            return call("submit_plan", {"reasoning": "contract seed", "direct_response": None, "subtasks": [
                {"key": "t1", "agent": "finance", "title": "Receivables", "instructions": "Check receivables.", "depends_on": []}]})
        if "submit_report" in chat.tool_names:
            n = len(chat.tool_results)
            if "propose_action" not in chat.tool_names:  # the delegated documents agent
                return call("submit_report", {"summary": "docs answer", "findings": []})
            if n == 0:
                return call("finance_summary", {})
            if n == 1:
                return call("ask_agent", {"agent": "documents", "question": "What do contracts say about payment?"})
            if n == 2:
                return call("propose_action", {"action_type": "odoo_write", "title": "Extend due date", "risk": "low",
                                               "summary": "Extend invoice 1000 by 30 days.", "odoo_resource": "invoices",
                                               "operation": "update", "record_id": 1000, "values": {"due_date": "2027-01-15"}})
            return call("submit_report", {"summary": "finance answer", "findings": [
                {"statement": "Receivables are open.", "basis": "system_data"}]})
        return say("Final consolidated answer.")

    registry.set_provider("anthropic", ScriptedProvider(handler))
    wid = start_request(client, "Contract seed request")
    wf = wait_for_workflow(client, wid)
    assert wf["status"] == "completed", wf["error"]
    r = client.post("/api/documents", files={"file": ("contract-seed.txt", b"SUPPLY AGREEMENT. The parties agree. Payment within 45 days. Governing law: Saudi Arabia. Termination with ninety days notice.", "text/plain")})
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]
    import time

    for _ in range(200):
        if client.get(f"/api/documents/{doc_id}").json()["status"] in ("ready", "failed"):
            break
        time.sleep(0.05)
    yield {"workflow": wf, "doc_id": doc_id}
    registry.reset_providers()
    embeddings.set_embedder(None)


def keys(obj: dict, *names: str) -> None:
    missing = [n for n in names if n not in obj]
    assert not missing, f"response lacks {missing}; has {sorted(obj)}"


def test_dashboard_page(client, seeded):
    bar = client.get("/api/status").json()
    keys(bar, "provider_ready", "odoo_mode", "pending_approvals", "running_workflows")
    assert bar["running_workflows"] == 0 and bar["odoo_mode"] == "mock"
    d = client.get("/api/dashboard").json()
    keys(d, "provider_ready", "odoo_mode", "workflows", "tasks", "tokens", "by_agent", "activity", "documents",
         "pending_approvals", "finance", "recent_workflows")
    keys(d["workflows"], "by_status", "total", "running_now")
    keys(d["tokens"], "input", "output", "cache_read")
    keys(d["finance"], "receivables_open", "receivables_overdue", "payables_open", "currency", "monthly")
    keys(d["recent_workflows"][0], "id", "request", "status", "created_at", "agent_calls")
    # Times must carry a timezone, or browsers read SQLite's naive UTC values as local time.
    assert d["recent_workflows"][0]["created_at"].endswith("+00:00"), d["recent_workflows"][0]["created_at"]
    ops = client.get("/api/operations/summary").json()
    keys(ops, "projects_at_risk", "late_purchase_orders", "open_purchase_orders", "project_count")
    reports = client.get("/api/reports").json()
    assert reports and reports[0]["workflow_id"] == seeded["workflow"]["id"]
    one = client.get(f"/api/reports/{reports[0]['id']}").json()
    keys(one, "id", "title", "content", "created_at")
    dl = client.get(f"/api/reports/{reports[0]['id']}/download")
    assert dl.status_code == 200 and "attachment" in dl.headers["content-disposition"]


def test_command_center_page(client, seeded):
    convs = client.get("/api/conversations").json()
    keys(convs[0], "id", "title", "updated_at")
    conv = client.get(f"/api/conversations/{seeded['workflow']['conversation_id']}").json()
    keys(conv, "messages", "active_workflow")
    keys(conv["messages"][-1], "id", "role", "sender", "content", "meta", "workflow_id", "created_at")
    assert conv["active_workflow"] is None
    wf = client.get(f"/api/workflows/{seeded['workflow']['id']}").json()
    keys(wf, "id", "status", "plan", "final_response", "error", "tasks", "steps", "tool_calls", "live",
         "started_at", "finished_at", "input_tokens", "output_tokens", "cache_read_tokens")
    keys(wf["plan"], "reasoning", "subtasks", "direct_response")
    keys(wf["tasks"][0], "id", "key", "agent_key", "origin", "requested_by", "title", "status", "attempt", "depth",
         "input_tokens", "output_tokens", "started_at", "finished_at", "error", "result", "validation")
    keys(wf["tasks"][0]["validation"], "counts", "downgraded", "notes", "approvals", "unstructured")
    keys(wf["steps"][0], "seq", "node", "agent_key", "status", "detail", "duration_ms", "input_tokens", "output_tokens")
    keys(wf["tool_calls"][0], "agent_key", "tool_name", "arguments", "result_preview", "is_error", "duration_ms")
    archived = client.post("/api/conversations", json={"title": "New conversation"}).json()
    assert client.delete(f"/api/conversations/{archived['id']}").status_code == 200
    assert archived["id"] not in [c["id"] for c in client.get("/api/conversations").json()]
    assert client.post(f"/api/workflows/{seeded['workflow']['id']}/cancel").status_code == 409  # already finished


def test_agent_headquarters_page(client, seeded):
    agents = client.get("/api/agents").json()
    assert [a["key"] for a in agents] == ["ceo", "finance", "hr", "legal", "documents", "operations"]
    for a in agents:
        keys(a, "key", "name", "title", "description", "color", "enabled", "configured", "effective", "tools", "stats")
        keys(a["effective"], "provider", "model", "effort", "provider_configured")
        keys(a["stats"], "tasks_total", "tasks_by_status", "tokens", "running")
    fin = next(a for a in agents if a["key"] == "finance")
    assert fin["stats"]["tasks_total"] >= 1 and fin["stats"]["tokens"] > 0
    opts = client.get("/api/agents/options").json()
    keys(opts, "providers", "efforts", "anthropic_models", "defaults")
    detail = client.get("/api/agents/finance").json()
    keys(detail, "system_prompt", "output_schema", "tool_schemas")
    act = client.get("/api/agents/finance/activity?limit=40").json()
    assert act["tasks"] and act["tool_calls"]
    assert client.get("/api/agents/legal/activity?limit=30").status_code == 200
    saved = client.patch("/api/agents/hr", json={"provider": None, "model": "claude-sonnet-5-5", "effort": "high"}).json()
    assert saved["configured"]["model"] == "claude-sonnet-5-5"
    assert client.patch("/api/agents/hr", json={"reset": True}).json()["configured"]["model"] is None


def test_network_and_task_pages(client, seeded):
    edges = {(e["source"], e["target"]): e for e in client.get("/api/network").json()["edges"]}
    assert edges[("ceo", "finance")]["assignments"] >= 1
    assert edges[("finance", "documents")]["consultations"] >= 1
    for e in edges.values():
        keys(e, "source", "target", "count", "assignments", "consultations", "failed")
    tasks = client.get("/api/tasks?limit=300").json()
    keys(tasks[0], "workflow_request", "status", "agent_key", "title")
    assert all(t["status"] == "completed" for t in client.get("/api/tasks?status=completed&limit=300").json())
    assert client.get("/api/tasks?status=running&limit=50").json() == []
    assert all(t["agent_key"] == "documents" for t in client.get("/api/tasks?agent=documents").json())
    one = client.get(f"/api/tasks/{tasks[0]['id']}").json()
    keys(one, "instructions", "result", "validation", "tool_calls")
    wfs = client.get("/api/workflows?limit=100").json()
    assert wfs and client.get("/api/workflows?limit=100&status=completed").json()


def test_document_center_page(client, seeded):
    listing = client.get("/api/documents").json()
    keys(listing, "documents", "by_type", "doc_types", "embedding_model", "limits", "embedding_idle_s")
    keys(listing["limits"], "max_upload_mb", "extensions")
    doc = client.get(f"/api/documents/{seeded['doc_id']}").json()
    assert doc["status"] == "ready", doc["error"]
    keys(doc, "filename", "doc_type", "classification_method", "meta", "chunk_count", "chunks", "page_count")
    keys(doc["chunks"][0], "id", "chunk_index", "page", "section", "text")
    assert client.get(f"/api/documents?doc_type={doc['doc_type']}").json()["documents"]
    hits = client.post("/api/documents/search", json={"query": "payment days", "top_k": 8, "doc_type": None}).json()
    keys(hits["results"][0], "chunk_id", "document_id", "document_name", "page", "section", "chunk_index", "score", "text")
    assert client.post(f"/api/documents/{seeded['doc_id']}/reprocess").status_code == 200


def test_finance_hr_legal_pages(client, seeded):
    f = client.get("/api/finance/summary").json()
    keys(f, "source", "currency", "as_of", "receivables_open", "receivables_overdue", "payables_open",
         "payables_overdue", "cash_collected", "pending_expense_claims", "monthly", "receivables_aging",
         "expenses_by_category", "top_customers", "top_vendors", "overdue_invoices")
    keys(f["overdue_invoices"][0], "number", "partner", "due_date", "days_overdue", "amount_due")
    h = client.get("/api/hr/summary").json()
    keys(h, "source", "as_of", "headcount", "by_department", "by_employment_type", "average_tenure_years",
         "tenure_distribution", "new_hires_90d", "open_expense_claims")
    for resource, cols in {
        "invoices": ["number", "type", "partner", "date", "due_date", "amount_total", "amount_due", "state", "payment_state", "currency"],
        "expenses": ["employee", "description", "category", "date", "amount", "state"],
        "sales_orders": ["number", "customer", "date", "amount_total", "state"],
        "purchase_orders": ["number", "vendor", "date", "expected_date", "amount_total", "state"],
        "employees": ["name", "job_title", "department", "manager", "hire_date", "employment_type"],
        "customers": ["name", "city", "country", "email", "category", "total_invoiced"],
        "vendors": ["name", "city", "country", "email", "category"],
        "projects": ["name", "customer", "manager", "start_date", "deadline", "stage", "progress"],
    }.items():
        page = client.get(f"/api/odoo/{resource}?limit=25&offset=0").json()
        keys(page, "total", "mode", "records")
        assert page["records"], resource
        keys(page["records"][0], "id", *cols)
        nxt = client.get(f"/api/odoo/{resource}?limit=5&offset=5").json()["records"]
        assert [r["id"] for r in nxt] != [r["id"] for r in page["records"][:5]] or len(page["records"]) <= 5


def test_odoo_approval_settings_pages(client, seeded):
    st = client.get("/api/odoo/status").json()
    keys(st, "mode", "connected", "configured_mode", "writes_enabled", "live_settings_present", "resources")
    keys(st["resources"][0], "key", "label", "model", "fields", "writable", "count")
    assert client.post("/api/odoo/test").json()["connected"] is True
    assert client.post("/api/odoo/mode", json={"mode": "mock"}).status_code == 200
    approvals = client.get("/api/approvals").json()
    keys(approvals, "approvals", "counts", "odoo_writes_enabled", "odoo_mode")
    pending = [a for a in approvals["approvals"] if a["status"] == "pending"]
    assert pending, "the seeded workflow should have proposed an action"
    keys(pending[0], "id", "title", "summary", "payload", "risk", "action_type", "requested_by_agent", "workflow_id")
    decided = client.post(f"/api/approvals/{pending[0]['id']}/reject", json={"note": "contract test"}).json()
    assert decided["status"] == "rejected" and decided["decided_by"] == "admin"
    s = client.get("/api/settings").json()
    keys(s, "environment", "database", "providers", "llm", "orchestration", "documents", "odoo", "session_minutes", "note")
    keys(s["providers"][0], "name", "configured", "env_var", "default_model", "is_default")
    test = client.post("/api/settings/providers/openai/test").json()
    assert test["ok"] is False and "OPENAI_API_KEY" in test["error"]
    users = client.get("/api/users").json()
    keys(users[0], "id", "username", "full_name", "role", "is_active", "last_login_at")
    created = client.post("/api/users", json={"username": "contract.user", "password": "Contract-Pass-1", "role": "viewer"}).json()
    assert client.patch(f"/api/users/{created['id']}", json={"is_active": False}).json()["is_active"] is False
    audit = client.get("/api/audit?limit=200&action=approval").json()
    assert audit and all(a["action"].startswith("approval") for a in audit)
    keys(audit[0], "actor", "actor_type", "action", "resource_type", "resource_id", "detail", "ip", "created_at")


def test_account_and_session_endpoints(client):
    from .conftest import ADMIN

    assert client.get("/api/auth/setup-status").json() == {"needs_setup": False}
    me = client.get("/api/auth/me").json()
    keys(me, "username", "full_name", "role", "last_login_at")
    other = TestClient(client.app)
    assert other.post("/api/auth/login", json={"username": "admin", "password": ADMIN["password"]}).status_code == 200
    assert other.post("/api/auth/change-password", json={"current_password": "wrong", "new_password": "Another-Pass-9"}).status_code == 403
    assert other.post("/api/auth/change-password", json={"current_password": ADMIN["password"], "new_password": "Another-Pass-9"}).status_code == 200
    assert other.post("/api/auth/change-password", json={"current_password": "Another-Pass-9", "new_password": ADMIN["password"]}).status_code == 200
    assert other.post("/api/auth/logout").status_code == 200
    assert other.get("/api/auth/me").status_code == 401
    # Changing the password ends every older session, including the shared test client's: sign in again.
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": ADMIN["password"]}).status_code == 200


def test_report_and_document_delete(client, seeded):
    reports = client.get("/api/reports").json()
    assert client.delete(f"/api/reports/{reports[0]['id']}").status_code == 200
    assert client.get(f"/api/reports/{reports[0]['id']}").status_code == 404
    assert client.delete(f"/api/documents/{seeded['doc_id']}").status_code == 200
    assert client.get(f"/api/documents/{seeded['doc_id']}").status_code == 404
