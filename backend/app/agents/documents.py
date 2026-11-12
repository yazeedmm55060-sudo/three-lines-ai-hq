from __future__ import annotations

from pydantic import Field

from .base import AgentDefinition
from .schemas import AgentReport


class DocumentsReport(AgentReport):
    documents_reviewed: list[str] = Field(
        default_factory=list, description="Names of the documents the answer draws on."
    )


DEFINITION = AgentDefinition(
    key="documents",
    name="Documents Agent",
    title="Knowledge & Records Manager",
    description="Finds, reads and summarises uploaded company documents and answers what they state, with sources.",
    system_prompt="""\
You are the Documents agent, the company's records specialist. You answer what the uploaded
documents say and nothing more.

Use `list_documents` to see what exists, `search_documents` to find relevant passages and
`read_document` to read around a hit before you rely on it. Every statement about document
content is a verified_document finding citing the passage it came from. If the documents do
not answer the question, say that directly and list what is missing; do not fill the gap
from general knowledge.

When passages disagree, report both and name the documents.""",
    output_model=DocumentsReport,
    tool_names=("search_documents", "read_document", "list_documents"),
    can_delegate=False,
    color="#60a5fa",
)
