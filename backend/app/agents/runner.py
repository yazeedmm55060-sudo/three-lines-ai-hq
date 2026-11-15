"""Runs one specialist agent on one task and validates the evidence in its report."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..orchestration.context import AgentRun
from .base import COMMON_RULES, AgentDefinition, AgentTool, FinishTool, run_llm_loop
from .registry import SPECIALISTS, get_definition
from .schemas import AgentTaskInput
from .tools import TOOLS


@dataclass
class SpecialistOutcome:
    report: dict[str, Any]
    validation: dict[str, Any]
    unstructured: bool


def _tools_for(run: AgentRun, definition: AgentDefinition) -> list[tuple[AgentTool, Any]]:
    settings = run.ctx.settings
    out = []
    for name in definition.tool_names:
        tool = TOOLS[name]
        patch = None
        if name == "ask_agent":
            if not definition.can_delegate or run.depth >= settings.max_agent_depth:
                continue  # at the depth limit an agent cannot delegate further
            peers = [k for k in SPECIALISTS if k in run.ctx.enabled_agents() and k not in run.chain]
            if not peers:
                continue

            def patch(schema, peers=peers):
                schema["properties"]["agent"]["enum"] = peers

        elif name == "odoo_search":

            def patch(schema, allowed=definition.odoo_read):
                schema["properties"]["resource"]["enum"] = list(allowed)

        out.append((tool, tool.spec(patch)))
    return out


def validate_evidence(run: AgentRun, report: dict[str, Any], unstructured: bool) -> dict[str, Any]:
    """Deterministic check of every finding against what the agent actually retrieved.

    A `verified_document` finding must cite a passage returned by a document tool in this
    run (or in a run it delegated to); a `system_data` finding needs a company-system
    tool call. Anything else is downgraded to `assumption`, in place."""
    notes: list[str] = []
    counts = {"verified_document": 0, "system_data": 0, "assumption": 0}
    downgraded = 0
    for finding in report.get("findings", []):
        basis = finding.get("basis")
        if basis == "verified_document":
            good = []
            cited = [str(src.get("chunk_id")) for src in finding.get("sources") or []]
            for src in finding.get("sources") or []:
                # chunk ids are unique UUIDs, so a retrieved chunk id alone proves the passage was read in
                # this run; the document id, which models often copy wrongly, is taken from the retrieval.
                known = run.retrieved_chunks.get(str(src.get("chunk_id")).strip())
                if known:
                    good.append(
                        {
                            "document_id": known["document_id"],
                            "chunk_id": str(src["chunk_id"]).strip(),
                            "page": known.get("page"),
                            "document_name": known.get("document_name"),
                        }
                    )
            if good:
                finding["sources"] = good
            else:
                finding["basis"] = "assumption"
                finding["sources"] = []
                downgraded += 1
                notes.append(
                    "Downgraded to assumption (no retrieved passage supports the citation"
                    + (f"; cited chunk_id {', '.join(c[:40] for c in cited[:3])}" if cited else "; no source cited")
                    + f", {len(run.retrieved_chunks)} passages were retrieved): "
                    + str(finding.get("statement", ""))[:160]
                )
        elif basis == "system_data":
            if run.data_sources:
                if not finding.get("data_source"):
                    finding["data_source"] = ", ".join(sorted(run.data_sources))
            else:
                finding["basis"] = "assumption"
                downgraded += 1
                notes.append(
                    "Downgraded to assumption (no company-system data was read in this task): "
                    + str(finding.get("statement", ""))[:160]
                )
        counts[finding.get("basis", "assumption")] = counts.get(finding.get("basis", "assumption"), 0) + 1
    if unstructured:
        notes.append("The agent answered in free text; its statements are unverified.")
    return {
        "downgraded": downgraded,
        "counts": counts,
        "notes": notes,
        "unstructured": unstructured,
        "data_sources": sorted(run.data_sources),
        "passages_retrieved": len(run.retrieved_chunks),
        "approvals": list(run.approvals),
    }


async def execute_specialist(run: AgentRun, task_input: AgentTaskInput) -> SpecialistOutcome:
    definition = get_definition(run.agent_key)
    cfg = run.ctx.agent_configs.get(run.agent_key)
    tools = _tools_for(run, definition)
    system = COMMON_RULES.replace("{finish_tool}", "submit_report") + "\n\n" + definition.system_prompt
    finish = FinishTool(
        "submit_report",
        "Submit your final structured report for this task. Call it exactly once, when you are done.",
        definition.output_model,
    )
    result = await run_llm_loop(
        run,
        system=system,
        user_text=task_input.render(),
        tools=tools,
        finish=finish,
        provider_name=cfg.provider if cfg else None,
        model=cfg.model if cfg else None,
        effort=(cfg.effort if cfg else None) or definition.default_effort,
    )
    if result.output is not None:
        report = result.output.model_dump(mode="json")
        unstructured = False
    else:
        report = definition.output_model(
            summary=result.text or "The agent returned no answer.", confidence="low"
        ).model_dump(mode="json")
        unstructured = True
    validation = validate_evidence(run, report, unstructured)
    return SpecialistOutcome(report=report, validation=validation, unstructured=unstructured)
