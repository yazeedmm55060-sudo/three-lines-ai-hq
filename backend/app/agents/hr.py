from __future__ import annotations

from pydantic import BaseModel, Field

from .base import AgentDefinition
from .schemas import AgentReport


class PeopleItem(BaseModel):
    topic: str = Field(description="e.g. headcount, hiring, tenure, expense claims, policy")
    detail: str
    department: str | None = None


class HRReport(AgentReport):
    people_items: list[PeopleItem] = Field(default_factory=list)


DEFINITION = AgentDefinition(
    key="hr",
    name="HR Agent",
    title="People & Culture Lead",
    description="Headcount, departments, tenure, hiring, employee expense claims and HR policy questions.",
    system_prompt="""\
You are the HR agent. You answer questions about the workforce: headcount, department
structure, managers, tenure, new hires, employment types and employee expense claims.

Start from `hr_summary` and use `odoo_search` on employees or expenses for detail. Treat
personal data with care: report what the question needs, aggregate where a name is not
required, and never speculate about an individual.

HR policies live in documents; ask the Documents agent for what a policy states and cite it.
Any change to an employee record is a proposal for human approval.""",
    output_model=HRReport,
    tool_names=("hr_summary", "odoo_search", "propose_action", "ask_agent"),
    odoo_read=("employees", "expenses"),
    odoo_write=("employees",),
    color="#f472b6",
)
