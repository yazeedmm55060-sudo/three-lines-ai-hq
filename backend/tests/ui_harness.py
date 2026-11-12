"""UI TEST HARNESS - not part of the application.

Starts the real backend on port 8000 with a throw-away SQLite database and the scripted
test provider from conftest.py, so the interface's live features (delegation, hand-offs,
retries, approvals, cancellation) can be exercised in a browser without an API key.

Everything the "model" says here is scripted and marked [SCRIPTED TEST OUTPUT]. The
tools, database, orchestration engine and WebSocket are the real ones. Never use this
to demonstrate the product: it exists only to verify that the UI reacts correctly.

    python tests/ui_harness.py
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)

from tests import conftest  # noqa: E402  (sets the test environment variables)

TMP = Path(tempfile.mkdtemp(prefix="aihq-ui-harness-"))
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{(TMP / 'harness.sqlite3').as_posix()}"
os.environ["UPLOAD_DIR"] = str(TMP / "uploads")
os.environ["RETRY_BACKOFF_S"] = "1"

from tests.conftest import ScriptedProvider, call, say  # noqa: E402

MARK = "[SCRIPTED TEST OUTPUT]"
STEP = 1.6  # seconds per scripted model turn, so the UI has something to animate


def agent_of(chat) -> str:
    m = re.search(r"You are the (\w+) agent", chat.config.system)
    return m.group(1).lower() if m else "ceo"


def report(summary: str, findings: list | None = None, **extra):
    return call("submit_report", {"summary": f"{MARK} {summary}", "findings": findings or [], "confidence": "medium", **extra})


async def handler(chat):
    await asyncio.sleep(STEP)
    request = chat.user_texts[0].lower()
    tools = chat.tool_names

    if "submit_analysis" in tools:  # document classification
        return call("submit_analysis", {"doc_type": "contract", "confidence": 0.9, "title": "Scripted classification",
                                        "summary": f"{MARK} classification produced by the UI harness.",
                                        "parties": [], "key_dates": [], "key_amounts": []})

    if "submit_plan" in tools:
        if "hello" in request.split("current request:")[-1]:
            return call("submit_plan", {"reasoning": "Greeting only.", "subtasks": [],
                                        "direct_response": f"{MARK} Hello. This is the UI harness, not a real model."})
        subtasks = [
            {"key": "t1", "agent": "finance", "title": "Review receivables and overdue invoices",
             "instructions": "Summarise open and overdue receivables.", "depends_on": []},
            {"key": "t2", "agent": "hr", "title": "Summarise headcount by department",
             "instructions": "Give headcount by department.", "depends_on": []},
            {"key": "t3", "agent": "operations", "title": "List projects at risk",
             "instructions": "List projects at risk using the finance result.", "depends_on": ["t1"]},
        ]
        if "slow" in request:
            subtasks = subtasks[:1]
        if "contract" in request.split("current request:")[-1]:
            subtasks = [{"key": "l1", "agent": "legal", "title": "Review contract termination and payment terms",
                         "instructions": "Find termination and payment clauses and cite them.", "depends_on": []}]
        return call("submit_plan", {"reasoning": f"{MARK} Finance and HR in parallel, Operations after Finance.",
                                    "subtasks": subtasks, "direct_response": None})

    if "submit_report" in tools:
        agent = agent_of(chat)
        n = len(chat.tool_results)
        if agent == "finance":
            if "slow" in request:
                await asyncio.sleep(120)
            if n == 0:
                return call("finance_summary", {})
            if n == 1 and "ask_agent" in tools:
                return call("ask_agent", {"agent": "documents", "question": "What do the contracts say about late payment?"})
            if n == 2 and "propose_action" in tools:
                return call("propose_action", {
                    "action_type": "odoo_write", "title": "Extend due date of invoice 1000", "risk": "low",
                    "summary": f"{MARK} Proposal created by the UI harness to exercise the approval centre.",
                    "odoo_resource": "invoices", "operation": "update", "record_id": 1000,
                    "values": {"due_date": "2027-01-15"}})
            data = json.loads(chat.tool_results[0][0].content)
            return report(
                f"Open receivables are {data['receivables_open']:,.0f} {data['currency']} (demo data).",
                findings=[
                    {"statement": f"Overdue receivables total {data['receivables_overdue']:,.0f} {data['currency']}.",
                     "basis": "system_data", "data_source": "odoo:invoices"},
                    {"statement": "Collections will probably improve next quarter.", "basis": "assumption"},
                    {"statement": "The contract allows 45 days to pay.", "basis": "verified_document",
                     "sources": [{"document_id": "none", "chunk_id": "none"}]},
                ],
                figures=[{"label": "Open receivables", "amount": data["receivables_open"], "currency": data["currency"]}],
            )
        if agent == "documents":
            if n == 0:
                return call("search_documents", {"query": "late payment interest", "top_k": 3})
            return report("No uploaded document covers late payment.", open_questions=["Upload the customer contracts."])
        if agent == "hr":
            if n == 0:
                return call("hr_summary", {})
            data = json.loads(chat.tool_results[0][0].content)
            return report(f"Headcount is {data['headcount']} (demo data).",
                          findings=[{"statement": f"There are {data['headcount']} employees.", "basis": "system_data"}])
        if agent == "legal":
            if n == 0:
                return call("search_documents", {"query": "termination notice payment days", "top_k": 3})
            passages = json.loads(chat.tool_results[0][0].content)["passages"]
            if not passages:
                return report("No uploaded contract was found.", open_questions=["Upload the contract to review."])
            p = passages[0]
            return report(
                f"Reviewed {p['document_name']}.",
                findings=[
                    {"statement": "Either party may terminate with ninety days written notice.", "basis": "verified_document",
                     "sources": [{"document_id": p["document_id"], "chunk_id": p["chunk_id"]}]},
                    {"statement": "The 1.5% monthly late interest may be hard to enforce.", "basis": "assumption"},
                ],
                risks=[{"title": "Short termination notice", "severity": "medium",
                        "explanation": "Ninety days may not cover a replacement supplier.", "clause_reference": "3"}],
            )
        if agent == "operations":
            if n == 0:
                return call("operations_summary", {})
            return report("Projects at risk were read from Odoo (demo data).",
                          action_items=[{"title": "Review late purchase orders", "owner": None, "due": None}])
        return report("Nothing to report.")

    return say(
        f"## {MARK}\n\nThis answer was produced by the **UI test harness**, not by a real model.\n\n"
        "- **System data:** figures came from the Odoo demo adapter.\n"
        "- **Assumption:** one finance claim was downgraded because its citation was not retrieved.\n"
        "- **Pending approval:** one proposed Odoo change is waiting in the approval centre.\n\n"
        "| Area | Status |\n|---|---|\n| Finance | done |\n| HR | done |\n| Operations | done |\n"
    )


def main() -> None:
    import uvicorn

    from app.config import get_settings
    from app.main import create_app
    from app.providers import registry

    get_settings.cache_clear()
    registry.reset_providers()
    registry.set_provider("anthropic", ScriptedProvider(handler))
    print("=" * 78)
    print(" UI TEST HARNESS: scripted model output, throw-away database. Not real AI.")
    print(f" data dir: {TMP}")
    print("=" * 78)
    uvicorn.run(create_app(), host="127.0.0.1", port=8000, log_level="warning")


if __name__ == "__main__":
    _ = conftest
    main()
