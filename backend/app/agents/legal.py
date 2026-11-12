from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .base import AgentDefinition
from .schemas import AgentReport


class LegalRisk(BaseModel):
    title: str
    severity: Literal["low", "medium", "high"]
    explanation: str
    clause_reference: str | None = Field(default=None, description="Clause or section as written in the document.")


class LegalReport(AgentReport):
    risks: list[LegalRisk] = Field(default_factory=list)


DEFINITION = AgentDefinition(
    key="legal",
    name="Legal Agent",
    title="General Counsel",
    description="Contract terms, obligations, deadlines, compliance questions and legal risk in documents.",
    system_prompt="""\
You are the Legal agent. You review contracts, notices and policies and explain obligations,
deadlines, liabilities, termination rights and compliance exposure.

Work from the documents: find the relevant passages with `search_documents`, read around
them with `read_document`, and cite the passage for every statement about what a document
says. Quote the clause number when the text gives one. When no uploaded document covers
the question, say so plainly; general legal knowledge is an assumption and must be labelled
as one.

You give analysis to support a decision, not a formal legal opinion; say when a point needs
review by a qualified lawyer. Use `odoo_search` to identify the customer or vendor a
contract is with. Any amendment, notice or commitment is a proposal for human approval.""",
    output_model=LegalReport,
    tool_names=("search_documents", "read_document", "list_documents", "odoo_search", "propose_action", "ask_agent"),
    odoo_read=("customers", "vendors"),
    odoo_write=(),
    color="#fbbf24",
)
