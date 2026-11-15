"""Orchestration tests: the real LangGraph engine, tools, database and API, driven by a
scripted provider so every guard rail can be forced and observed."""
from __future__ import annotations

import asyncio
import json
import re
import time

import pytest
from fastapi.testclient import TestClient

from app.agents.schemas import Plan, PlannedTask
from app.config import get_settings
from app.orchestration.engine import validate_plan
from app.providers.base import ProviderError

from .conftest import call, say, start_request, wait_for_workflow

ENABLED = ["ceo", "finance", "hr", "legal", "documents", "operations"]


def agent_of(chat) -> str:
    m = re.search(r"You are the (\w+) agent", chat.config.system)
    return m.group(1).lower() if m else "ceo"


def report(summary="done", findings=None, **extra):
    return call("submit_report", {"summary": summary, "findings": findings or [], "confidence": "high", **extra})


def plan(*tasks, direct=None):
    return call("submit_plan", {
        "reasoning": "test plan",
        "subtasks": [{"key": k, "agent": a, "title": f"{a} task", "instructions": f"do {a} work", "depends_on": d}
                     for k, a, d in tasks],
        "direct_response": direct,
    })


def simple_handler(specialist):
    """CEO plans via `specialist['plan']`, specialists run `specialist[agent]`, CEO consolidates."""
    def handler(chat):
        if "submit_plan" in chat.tool_names:
            return specialist["plan"](chat)
        if "submit_report" in chat.tool_names:
            return specialist[agent_of(chat)](chat)
        return say(specialist.get("final", "FINAL ANSWER"))
    return handler


@pytest.fixture
def settings_override():
    s = get_settings()
    saved = {}

    def apply(**kw):
        for k, v in kw.items():
            saved.setdefault(k, getattr(s, k))
            setattr(s, k, v)

    yield apply
    for k, v in saved.items():
        setattr(s, k, v)


# --------------------------------------------------------------------------- no fake answers
def test_request_is_refused_when_no_provider_key(client):
    conv = client.post("/api/conversations", json={"title": "New conversation"}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "How is cash flow?"})
    assert r.status_code == 503
    assert "ANTHROPIC_API_KEY" in r.json()["detail"]
    assert client.get("/api/workflows").json() == []
    assert client.get(f"/api/conversations/{conv['id']}").json()["messages"] == []


# --------------------------------------------------------------------------- happy path
def test_full_workflow_with_parallel_tasks_dependencies_and_trace(client, scripted):
    seen = {}

    def finance(chat):
        if not chat.tool_results:
            return call("finance_summary", {})
        data = json.loads(chat.tool_results[0][0].content)
        return report(f"Open receivables: {data['receivables_open']}", findings=[
            {"statement": "Receivables are open.", "basis": "system_data", "data_source": "odoo:invoices"}])

    def hr(chat):  # claims system data without reading any -> must be downgraded
        return report("24 people", findings=[{"statement": "Headcount is 24.", "basis": "system_data"}])

    def operations(chat):
        seen["ops_input"] = chat.user_texts[0]
        return report("ops ok")

    provider = scripted(simple_handler({
        "plan": lambda chat: plan(("t1", "finance", []), ("t2", "hr", []), ("t3", "operations", ["t1"])),
        "finance": finance, "hr": hr, "operations": operations, "final": "Consolidated answer.",
    }))
    wid = start_request(client, "Give me a company status update")
    wf = wait_for_workflow(client, wid)

    assert wf["status"] == "completed" and wf["final_response"] == "Consolidated answer."
    assert wf["agent_calls"] == 3
    assert wf["input_tokens"] > 0 and wf["output_tokens"] > 0
    tasks = {t["key"]: t for t in wf["tasks"]}
    assert {k: t["status"] for k, t in tasks.items()} == {"t1": "completed", "t2": "completed", "t3": "completed"}
    # t3 waited for t1 and received its result as context.
    assert tasks["t3"]["started_at"] >= tasks["t1"]["finished_at"]
    assert "Results from earlier tasks" in seen["ops_input"] and "Open receivables" in seen["ops_input"]
    # Evidence validation: finance keeps system_data, hr is downgraded.
    assert tasks["t1"]["result"]["findings"][0]["basis"] == "system_data"
    assert tasks["t1"]["validation"]["data_sources"] == ["odoo:expenses", "odoo:invoices"]
    assert tasks["t2"]["result"]["findings"][0]["basis"] == "assumption"
    assert tasks["t2"]["validation"]["downgraded"] == 1
    # Execution trace.
    nodes = [s["node"] for s in wf["steps"]]
    assert nodes[0] == "plan" and nodes[-1] == "consolidate" and "validate" in nodes
    assert nodes.count("dispatch") == 2 and nodes.count("agent") == 3
    assert [s["seq"] for s in wf["steps"]] == sorted(s["seq"] for s in wf["steps"])
    assert all(s["status"] == "ok" and s["duration_ms"] is not None for s in wf["steps"])
    assert [c["tool_name"] for c in wf["tool_calls"]] == ["finance_summary"]
    # Conversation + report persisted.
    conv = client.get(f"/api/conversations/{wf['conversation_id']}").json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    assert conv["messages"][1]["content"] == "Consolidated answer."
    reports = client.get("/api/reports").json()
    assert reports and reports[0]["workflow_id"] == wid
    md = client.get(f"/api/reports/{reports[0]['id']}/download")
    assert md.status_code == 200 and "Consolidated answer." in md.text
    # The consolidation prompt received the validation notes.
    final_chat = provider.sessions[-1]
    assert "Downgraded to assumption" in final_chat.user_texts[0]


def test_direct_response_skips_specialists(client, scripted):
    scripted(simple_handler({"plan": lambda chat: plan(direct="Hello! I coordinate five specialists.")}))
    wf = wait_for_workflow(client, start_request(client, "hi"))
    assert wf["status"] == "completed" and wf["final_response"].startswith("Hello!")
    assert wf["tasks"] == [] and wf["agent_calls"] == 0


def test_conversation_history_reaches_the_ceo(client, scripted):
    provider = scripted(simple_handler({"plan": lambda chat: plan(direct="ok")}))
    conv = client.post("/api/conversations", json={"title": "New conversation"}).json()
    for text in ("first question", "second question"):
        r = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": text})
        wait_for_workflow(client, r.json()["workflow"]["id"])
    second_plan_input = provider.sessions[-1].user_texts[0]
    assert "first question" in second_plan_input and "Current request:\nsecond question" in second_plan_input


# --------------------------------------------------------------------------- plan validation
def _plan(*tasks, direct=None):
    return Plan(reasoning="r", direct_response=direct,
                subtasks=[PlannedTask(key=k, agent=a, title="t", instructions="i", depends_on=d) for k, a, d in tasks])


def test_validate_plan_rules():
    assert validate_plan(_plan(("a", "finance", [])), ENABLED, 6) == []
    assert validate_plan(_plan(direct="hello"), ENABLED, 6) == []
    assert "direct_response" in validate_plan(_plan(), ENABLED, 6)[0]
    assert "not available" in " ".join(validate_plan(_plan(("a", "ceo", [])), ENABLED, 6))
    assert "not available" in " ".join(validate_plan(_plan(("a", "hr", [])), ["ceo", "finance"], 6))
    assert "unique" in " ".join(validate_plan(_plan(("a", "hr", []), ("a", "finance", [])), ENABLED, 6))
    assert "itself" in " ".join(validate_plan(_plan(("a", "hr", ["a"])), ENABLED, 6))
    assert "unknown key" in " ".join(validate_plan(_plan(("a", "hr", ["zz"])), ENABLED, 6))
    assert "cycle" in " ".join(validate_plan(_plan(("a", "hr", ["b"]), ("b", "finance", ["a"])), ENABLED, 6))
    many = [(f"t{i}", "finance", []) for i in range(7)]
    assert "At most 6" in " ".join(validate_plan(_plan(*many), ENABLED, 6))


def test_invalid_plan_is_sent_back_to_the_ceo_and_fixed(client, scripted):
    def planner(chat):
        if not chat.tool_results:
            return plan(("a", "marketing", ["b"]), ("b", "finance", ["a"]))
        assert chat.tool_results[0][0].is_error and "not available" in chat.tool_results[0][0].content
        return plan(("a", "finance", []))

    scripted(simple_handler({"plan": planner, "finance": lambda chat: report("ok")}))
    wf = wait_for_workflow(client, start_request(client, "plan twice"))
    assert wf["status"] == "completed"
    assert [t["agent_key"] for t in wf["tasks"]] == ["finance"]


# --------------------------------------------------------------------------- delegation limits
def test_delegation_creates_child_task_and_blocks_self_ceo_and_depth(client, scripted):
    log = {}

    def finance(chat):
        n = len(chat.tool_results)
        if n == 0:
            return call("ask_agent", {"agent": "hr", "question": "How many people work in Finance?"})
        if n == 1:
            log["hr_answer"] = json.loads(chat.tool_results[0][0].content)
            return call("ask_agent", {"agent": "finance", "question": "ask myself something"})
        if n == 2:
            log["self"] = chat.tool_results[1][0]
            return call("ask_agent", {"agent": "ceo", "question": "ask the boss something"})
        log["ceo"] = chat.tool_results[2][0]
        return report("finance done", findings=[{"statement": "HR says 3.", "basis": "system_data"}])

    def hr(chat):
        log["hr_tools"] = set(chat.tool_names)
        if not chat.tool_results:
            return call("hr_summary", {})
        return report("Three people.", findings=[{"statement": "3 in Finance", "basis": "system_data"}])

    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])), "finance": finance, "hr": hr}))
    wf = wait_for_workflow(client, start_request(client, "delegate please"))
    assert wf["status"] == "completed"
    parent = next(t for t in wf["tasks"] if t["origin"] == "plan")
    child = next(t for t in wf["tasks"] if t["origin"] == "agent_request")
    assert child["agent_key"] == "hr" and child["requested_by"] == "finance"
    assert child["parent_task_id"] == parent["id"] and child["depth"] == 2 and child["status"] == "completed"
    assert log["hr_answer"]["agent"] == "hr" and log["hr_answer"]["summary"] == "Three people."
    # Depth limit 2: the delegated agent no longer has ask_agent at all.
    assert "ask_agent" not in log["hr_tools"]
    assert log["self"].is_error and "already part of this request chain" in log["self"].content
    assert log["ceo"].is_error and "not a specialist" in log["ceo"].content
    # Evidence gathered by the delegate backs the caller's claim.
    assert parent["result"]["findings"][0]["basis"] == "system_data"
    assert wf["agent_calls"] == 2
    edges = {(e["source"], e["target"]): e for e in client.get("/api/network").json()["edges"]}
    assert edges[("finance", "hr")]["consultations"] >= 1 and edges[("ceo", "finance")]["assignments"] >= 1


def test_delegation_loop_a_to_b_to_a_is_refused(client, scripted, settings_override):
    settings_override(max_agent_depth=3)
    log = {}

    def finance(chat):
        if not chat.tool_results:
            return call("ask_agent", {"agent": "hr", "question": "question for hr"})
        return report("done")

    def hr(chat):
        log["hr_has_ask"] = "ask_agent" in chat.tool_names
        if not chat.tool_results:
            return call("ask_agent", {"agent": "finance", "question": "bounce back to finance"})
        log["bounce"] = chat.tool_results[0][0]
        return report("hr done")

    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])), "finance": finance, "hr": hr}))
    wf = wait_for_workflow(client, start_request(client, "loop attempt"))
    assert wf["status"] == "completed"
    assert log["hr_has_ask"] is True  # depth 2 of 3: delegation is allowed, but not back up the chain
    assert log["bounce"].is_error and "would loop" in log["bounce"].content
    assert wf["agent_calls"] == 2  # finance + hr; the bounce never ran


def test_agent_call_limit_stops_extra_work(client, scripted, settings_override):
    settings_override(max_agent_calls=1, max_parallel_agents=1)
    scripted(simple_handler({
        "plan": lambda chat: plan(("t1", "finance", []), ("t2", "hr", [])),
        "finance": lambda chat: report("ok"), "hr": lambda chat: report("ok"),
    }))
    wf = wait_for_workflow(client, start_request(client, "too many calls"))
    statuses = sorted(t["status"] for t in wf["tasks"])
    assert statuses == ["completed", "failed"]
    failed = next(t for t in wf["tasks"] if t["status"] == "failed")
    assert "agent calls" in failed["error"]
    assert wf["status"] == "completed" and wf["agent_calls"] == 1


# --------------------------------------------------------------------------- retries, timeouts, budget
def test_retryable_error_is_retried_and_non_retryable_is_not(client, scripted):
    attempts = {"finance": 0, "hr": 0}

    def finance(chat):
        attempts["finance"] += 1
        if attempts["finance"] == 1:
            raise ProviderError("rate limited", code="rate_limited", retryable=True)
        return report("recovered")

    def hr(chat):
        attempts["hr"] += 1
        raise ProviderError("bad request", code="bad_request", retryable=False)

    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", []), ("t2", "hr", [])),
                             "finance": finance, "hr": hr}))
    wf = wait_for_workflow(client, start_request(client, "retry test"))
    tasks = {t["key"]: t for t in wf["tasks"]}
    assert tasks["t1"]["status"] == "completed" and tasks["t1"]["attempt"] == 2
    assert tasks["t2"]["status"] == "failed" and tasks["t2"]["attempt"] == 1 and "bad request" in tasks["t2"]["error"]
    assert attempts == {"finance": 2, "hr": 1}
    agent_steps = [s for s in wf["steps"] if s["node"] == "agent"]
    assert sorted(s["status"] for s in agent_steps) == ["error", "error", "ok"]


def test_retries_are_capped(client, scripted, settings_override):
    settings_override(max_retries=2)
    count = {"n": 0}

    def finance(chat):
        count["n"] += 1
        raise ProviderError("server error", code="api_error", retryable=True)

    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])), "finance": finance}))
    wf = wait_for_workflow(client, start_request(client, "always failing"))
    assert count["n"] == 3  # first try + 2 retries
    assert wf["tasks"][0]["status"] == "failed" and wf["tasks"][0]["attempt"] == 3


def test_agent_timeout_fails_the_task_not_the_system(client, scripted, settings_override):
    settings_override(agent_timeout_s=0.2, max_retries=0)

    async def slow(chat):
        await asyncio.sleep(5)
        return report("never")

    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])), "finance": slow}))
    started = time.time()
    wf = wait_for_workflow(client, start_request(client, "slow agent"))
    assert time.time() - started < 4
    assert wf["tasks"][0]["status"] == "failed" and "Timed out" in wf["tasks"][0]["error"]
    assert wf["status"] == "completed"  # the CEO still reports the gap


def test_workflow_timeout(client, scripted, settings_override):
    settings_override(workflow_timeout_s=0.3)

    async def slow(chat):
        await asyncio.sleep(5)
        return report("never")

    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])), "finance": slow}))
    wf = wait_for_workflow(client, start_request(client, "slow workflow"))
    assert wf["status"] == "timed_out" and "exceeded" in wf["error"]
    assert wf["tasks"][0]["status"] == "failed"
    conv = client.get(f"/api/conversations/{wf['conversation_id']}").json()
    assert conv["messages"][-1]["meta"]["error"] is True and conv["active_workflow"] is None


def test_token_budget_stops_the_workflow(client, scripted, settings_override):
    settings_override(workflow_token_budget=150, max_retries=0)
    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])), "finance": lambda chat: report("ok")}))
    wf = wait_for_workflow(client, start_request(client, "expensive"))
    assert wf["status"] == "failed" and "Token budget" in wf["error"]


def test_cancellation(client, scripted):
    started = {"flag": False}

    async def slow(chat):
        started["flag"] = True
        await asyncio.sleep(30)
        return report("never")

    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])), "finance": slow}))
    wid = start_request(client, "cancel me")
    deadline = time.time() + 5
    while not started["flag"] and time.time() < deadline:
        time.sleep(0.02)
    assert started["flag"]
    # A second request in the same conversation is refused while this one runs.
    conv_id = client.get(f"/api/workflows/{wid}").json()["conversation_id"]
    assert client.post(f"/api/conversations/{conv_id}/messages", json={"content": "again"}).status_code == 409
    assert client.post(f"/api/workflows/{wid}/cancel").status_code == 200
    wf = wait_for_workflow(client, wid, timeout=5)
    assert wf["status"] == "cancelled"
    assert wf["tasks"][0]["status"] == "cancelled"
    assert client.post(f"/api/workflows/{wid}/cancel").status_code == 409


# --------------------------------------------------------------------------- output discipline
def test_plain_text_answer_gets_one_redo_then_structured(client, scripted):
    runs = {"n": 0}

    def finance(chat):
        if chat.turns == 1:
            runs["n"] += 1
        if runs["n"] == 1:
            return say("Here is my answer as plain text.")
        assert "Note from the orchestrator" in chat.user_texts[0]
        return report("structured now")

    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])), "finance": finance}))
    wf = wait_for_workflow(client, start_request(client, "sloppy agent"))
    task = wf["tasks"][0]
    assert task["status"] == "completed" and task["result"]["summary"] == "structured now"
    assert task["attempt"] == 2 and task["validation"]["unstructured"] is False
    assert [s["node"] for s in wf["steps"]].count("validate") == 2


def test_invalid_report_and_tool_arguments_are_returned_to_the_agent(client, scripted):
    log = {}

    def finance(chat):
        n = len(chat.tool_results)
        if n == 0:
            return call("odoo_search", {"resource": "employees"})          # not a finance resource
        if n == 1:
            return call("odoo_search", {"resource": "invoices", "limit": 999})  # schema violation
        if n == 2:
            return call("run_shell", {"command": "rm -rf /"})               # no such tool
        if n == 3:
            return call("submit_report", {"findings": []})                  # summary missing
        log["results"] = [r[0] for r in chat.tool_results]
        return report("valid at last")

    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])), "finance": finance}))
    wf = wait_for_workflow(client, start_request(client, "bad calls"))
    assert wf["tasks"][0]["status"] == "completed"
    r = log["results"]
    assert all(x.is_error for x in r)
    assert "may not read 'employees'" in r[0].content
    assert "limit" in r[1].content
    assert "Unknown tool 'run_shell'" in r[2].content
    assert "summary" in r[3].content
    recorded = [(c["tool_name"], c["is_error"]) for c in wf["tool_calls"]]
    assert recorded == [("odoo_search", True), ("odoo_search", True), ("run_shell", True)]


def test_tool_round_limit(client, scripted, settings_override):
    settings_override(max_tool_rounds=3, max_retries=0)
    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])),
                             "finance": lambda chat: call("finance_summary", {})}))
    wf = wait_for_workflow(client, start_request(client, "endless tools"))
    assert wf["tasks"][0]["status"] == "failed" and "3 tool rounds" in wf["tasks"][0]["error"]
    assert len(wf["tool_calls"]) == 3


def test_refusal_is_reported_not_papered_over(client, scripted):
    from app.providers.base import LLMTurn, Usage

    def planner(chat):
        return LLMTurn(text="", tool_calls=[], usage=Usage(10, 0), stop_reason="refusal",
                       model="scripted-test-model", detail="policy")

    scripted(simple_handler({"plan": planner}))
    wf = wait_for_workflow(client, start_request(client, "refuse me"))
    assert wf["status"] == "failed" and "declined" in wf["error"]
    assert wf["final_response"] is None


# --------------------------------------------------------------------------- approvals
def _propose(values_resource="invoices"):
    return call("propose_action", {
        "action_type": "odoo_write", "title": "Extend due date", "risk": "low",
        "summary": "Customer asked for 30 more days on invoice 1000.",
        "odoo_resource": values_resource, "operation": "update", "record_id": 1000,
        "values": {"due_date": "2027-01-15"},
    })


def test_agents_can_only_propose_and_humans_decide(client, scripted, settings_override):
    log = {}

    def finance(chat):
        n = len(chat.tool_results)
        if n == 0:
            return _propose("employees")       # outside finance's write scope
        if n == 1:
            log["refused"] = chat.tool_results[0][0]
            return call("propose_action", {"action_type": "odoo_write", "title": "Change total", "risk": "high",
                                           "summary": "Try to edit the invoice total directly.",
                                           "odoo_resource": "invoices", "operation": "update", "record_id": 1000,
                                           "values": {"amount_total": 1}})
        if n == 2:
            log["field"] = chat.tool_results[1][0]
            return _propose()
        if n == 3:
            log["queued"] = json.loads(chat.tool_results[2][0].content)
            return call("propose_action", {"action_type": "financial_transaction", "title": "Pay vendor",
                                           "summary": "Pay bill 1005 to the vendor in full.", "risk": "high",
                                           "amount": 5000, "currency": "SAR"})
        return report("Two actions await approval.")

    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])), "finance": finance}))
    wf = wait_for_workflow(client, start_request(client, "extend the due date and pay the vendor"))
    assert wf["status"] == "completed"
    assert log["refused"].is_error and "may not propose writes to 'employees'" in log["refused"].content
    assert log["field"].is_error and "not writable" in log["field"].content
    assert log["queued"]["status"] == "pending"
    assert len(wf["tasks"][0]["validation"]["approvals"]) == 2

    listing = client.get("/api/approvals?status=pending").json()
    pending = {a["action_type"]: a for a in listing["approvals"]}
    assert set(pending) == {"odoo_write", "financial_transaction"}
    assert listing["odoo_writes_enabled"] is False
    before = client.get("/api/odoo/invoices?limit=200").json()["records"]
    assert next(r for r in before if r["id"] == 1000)["due_date"] != "2027-01-15"  # nothing written yet

    # Only an administrator may decide.
    client.post("/api/users", json={"username": "op2", "password": "Oper-Passw0rd-2", "role": "operator"})
    oper = TestClient(client.app)
    oper.post("/api/auth/login", json={"username": "op2", "password": "Oper-Passw0rd-2"})
    assert oper.post(f"/api/approvals/{pending['odoo_write']['id']}/approve", json={}).status_code == 403

    # Approved while Odoo is read-only: recorded, not executed.
    r = client.post(f"/api/approvals/{pending['odoo_write']['id']}/approve", json={"note": "fine"}).json()
    assert r["status"] == "approved" and r["execution_result"]["executed"] is False
    assert "read-only" in r["execution_result"]["reason"] and r["decided_by"] == "admin"
    assert client.post(f"/api/approvals/{pending['odoo_write']['id']}/approve", json={}).status_code == 409

    r = client.post(f"/api/approvals/{pending['financial_transaction']['id']}/reject", json={"note": "no budget"}).json()
    assert r["status"] == "rejected" and r["decision_note"] == "no budget"

    # With writes enabled the approved change is executed (in the demo adapter here).
    from app.odoo import service as odoo_service

    settings_override(odoo_allow_write=True)
    odoo_service.set_adapter(None)
    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])),
                             "finance": lambda chat: _propose() if not chat.tool_results else report("queued")}))
    wait_for_workflow(client, start_request(client, "extend the due date again"))
    new = client.get("/api/approvals?status=pending").json()["approvals"][0]
    done = client.post(f"/api/approvals/{new['id']}/approve", json={}).json()
    assert done["status"] == "executed" and done["execution_result"]["executed"] is True
    after = client.get("/api/odoo/invoices?limit=200").json()["records"]
    assert next(r for r in after if r["id"] == 1000)["due_date"] == "2027-01-15"
    odoo_service.set_adapter(None)

    actions = [a["action"] for a in client.get("/api/audit?action=approval&limit=50").json()]
    assert {"approval.approved", "approval.rejected", "approval.execution"} <= set(actions)


# --------------------------------------------------------------------------- agent configuration
def test_agent_configuration_and_disabling(client, scripted):
    agents = {a["key"]: a for a in client.get("/api/agents").json()}
    assert set(agents) == set(ENABLED)
    assert agents["finance"]["effective"]["model"] == "claude-opus-5-5"
    detail = client.get("/api/agents/legal").json()
    assert "Legal agent" in detail["system_prompt"]["role"] and "risks" in detail["output_schema"]["properties"]
    assert {t["name"] for t in detail["tools"]} >= {"search_documents", "propose_action"}

    assert client.patch("/api/agents/finance", json={"model": "not-a-model"}).status_code == 422
    assert client.patch("/api/agents/ceo", json={"enabled": False}).status_code == 422
    ok = client.patch("/api/agents/finance", json={"model": "claude-haiku-5-5", "effort": "low"}).json()
    assert ok["effective"]["model"] == "claude-haiku-5-5" and ok["effective"]["effort"] == "low"

    assert client.patch("/api/agents/hr", json={"enabled": False}).json()["enabled"] is False
    log = {}

    def planner(chat):
        log["roster"] = chat.config.system
        if not chat.tool_results:
            return plan(("a", "hr", []))
        log["error"] = chat.tool_results[0][0].content
        return plan(("a", "finance", []))

    def finance(chat):
        log["model"], log["effort"] = chat.config.model, chat.config.effort
        return report("ok")

    scripted(simple_handler({"plan": planner, "finance": finance}))
    wf = wait_for_workflow(client, start_request(client, "who is available"))
    assert wf["status"] == "completed"
    assert "- hr (" not in log["roster"] and "- finance (" in log["roster"]
    assert "agent 'hr' is not available" in log["error"]
    assert log["model"] == "claude-haiku-5-5" and log["effort"] == "low"

    client.patch("/api/agents/hr", json={"enabled": True})
    reset = client.patch("/api/agents/finance", json={"reset": True}).json()
    assert reset["configured"] == {"provider": None, "model": None, "effort": None}


# --------------------------------------------------------------------------- live events
def test_websocket_streams_workflow_events(client, scripted):
    scripted(simple_handler({
        "plan": lambda chat: plan(("t1", "finance", [])),
        "finance": lambda chat: call("finance_summary", {}) if not chat.tool_results else report("ok"),
    }))
    with client.websocket_connect("/ws", headers={"Origin": "http://localhost:3000"}) as ws:
        assert ws.receive_json()["type"] == "hello"
        wid = start_request(client, "stream me")
        events = []
        while True:
            e = ws.receive_json()
            if e.get("workflow_id") == wid:
                events.append(e)
                if e["type"] == "workflow.finished":
                    break
    types = [e["type"] for e in events]
    assert types[0] == "workflow.started" and types[-1] == "workflow.finished"
    for expected in ("workflow.plan", "task.updated", "agent.message", "tool.call", "step.started",
                     "step.finished", "workflow.validated"):
        assert expected in types, expected
    kinds = [(e["sender"], e["recipient"], e["kind"]) for e in events if e["type"] == "agent.message"]
    assert ("ceo", "finance", "assign") in kinds and ("finance", "ceo", "report") in kinds
    assert events[-1]["status"] == "completed" and events[-1]["usage"]["input_tokens"] > 0


def test_dashboard_and_task_listing(client):
    d = client.get("/api/dashboard").json()
    assert d["workflows"]["total"] >= 15 and d["workflows"]["running_now"] == 0
    assert d["tasks"]["by_status"]["completed"] >= 10
    assert len(d["activity"]) == 14 and d["activity"][-1]["workflows"] == d["workflows"]["total"]
    assert d["tokens"]["input"] > 0 and d["finance"]["receivables_open"] > 0
    failed = client.get("/api/tasks?status=failed").json()
    assert failed and all(t["status"] == "failed" for t in failed)
    only_hr = client.get("/api/tasks?agent=hr").json()
    assert only_hr and all(t["agent_key"] == "hr" for t in only_hr)
    one = client.get(f"/api/tasks/{failed[0]['id']}").json()
    assert "instructions" in one and "tool_calls" in one
    act = client.get("/api/agents/finance/activity").json()
    assert act["tasks"] and any(c["tool_name"] == "finance_summary" for c in act["tool_calls"])


def test_the_same_change_proposed_twice_is_one_approval(client, scripted):
    def finance(chat):
        n = len(chat.tool_results)
        if n < 2:
            return _propose()  # the model files the same change twice
        return report("Queued once.")

    scripted(simple_handler({"plan": lambda chat: plan(("t1", "finance", [])), "finance": finance}))
    wf = wait_for_workflow(client, start_request(client, "extend the due date"))
    assert wf["status"] == "completed"
    pending = [a for a in client.get("/api/approvals?status=pending").json()["approvals"]
               if a["workflow_id"] == wf["id"]]
    assert len(pending) == 1
    assert len(wf["tasks"][0]["validation"]["approvals"]) == 1
