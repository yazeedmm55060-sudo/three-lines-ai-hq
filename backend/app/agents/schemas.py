"""Structured input/output contracts shared by every agent."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Basis = Literal["verified_document", "system_data", "assumption"]


class SourceRef(BaseModel):
    """Points at a document passage the agent retrieved during this task."""

    document_id: str
    chunk_id: str
    page: int | None = None
    document_name: str | None = None


class Finding(BaseModel):
    statement: str = Field(description="One specific, self-contained statement.")
    basis: Basis = Field(
        description=(
            "verified_document = stated in a passage you retrieved in this task (cite it in sources); "
            "system_data = returned by a company-system tool in this task (name it in data_source); "
            "assumption = anything else, including your own reasoning and estimates."
        )
    )
    sources: list[SourceRef] = Field(default_factory=list)
    data_source: str | None = Field(default=None, description="e.g. 'odoo:invoices'")


class Metric(BaseModel):
    label: str
    value: float
    unit: str | None = None


class AgentReport(BaseModel):
    """Base output schema. Each agent module extends it with domain fields."""

    summary: str = Field(description="Direct answer to the task in a few sentences.")
    findings: list[Finding] = Field(default_factory=list)
    metrics: list[Metric] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(
        default_factory=list, description="Information that is missing or needs a human answer."
    )
    confidence: Literal["low", "medium", "high"] = "medium"


class DependencyResult(BaseModel):
    task_key: str
    agent: str
    title: str
    summary: str
    findings: list[Finding] = Field(default_factory=list)


class AgentTaskInput(BaseModel):
    """Structured input every specialist receives."""

    title: str = Field(max_length=300)
    instructions: str
    original_request: str
    requested_by: str
    context: list[DependencyResult] = Field(default_factory=list)

    def render(self) -> str:
        parts = [
            f"# Task: {self.title}",
            f"Requested by: {self.requested_by}",
            "",
            "## Instructions",
            self.instructions,
            "",
            "## Original user request (for context)",
            self.original_request,
        ]
        if self.context:
            parts += ["", "## Results from earlier tasks"]
            for dep in self.context:
                parts.append(f"### {dep.task_key} — {dep.agent}: {dep.title}")
                parts.append(dep.summary)
                for f in dep.findings[:12]:
                    parts.append(f"- [{f.basis}] {f.statement}")
        return "\n".join(parts)


class PlannedTask(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9_]{1,24}$", description="Short unique id, e.g. t1")
    agent: str = Field(description="Key of the specialist agent that should do this task.")
    title: str = Field(max_length=200, description="Short title shown to the user, in the language of the user's request.")
    instructions: str = Field(description="Self-contained brief: what to find out and what to return.")
    depends_on: list[str] = Field(
        default_factory=list, description="Keys of tasks whose results this task needs first."
    )


class Plan(BaseModel):
    reasoning: str = Field(
        description="One or two sentences on why this decomposition, shown to the user: write them in the "
        "language of the user's request."
    )
    subtasks: list[PlannedTask] = Field(default_factory=list)
    direct_response: str | None = Field(
        default=None,
        description="Set only when no specialist is needed; then subtasks must be empty.",
    )
