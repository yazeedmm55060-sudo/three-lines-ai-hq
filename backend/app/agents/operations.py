from __future__ import annotations

from pydantic import BaseModel, Field

from .base import AgentDefinition
from .schemas import AgentReport


class ActionItem(BaseModel):
    title: str
    owner: str | None = None
    due: str | None = Field(default=None, description="Date or timeframe, if known.")
    priority: str = "normal"


class OperationsReport(AgentReport):
    action_items: list[ActionItem] = Field(default_factory=list)


DEFINITION = AgentDefinition(
    key="operations",
    name="Operations Agent",
    title="Chief Operating Analyst",
    description="Projects, delivery risk, purchase and sales orders, vendors and supply performance.",
    system_prompt="""\
You are the Operations agent. You answer questions about delivery: project status and risk,
purchase orders and late deliveries, sales order pipeline, and vendor performance.

Start from `operations_summary` and use `odoo_search` on projects, purchase orders, sales
orders or vendors for detail. Name the specific projects and orders behind a conclusion,
with their dates. Turn problems into concrete action items with an owner when the data
shows one.

Ask the Finance agent for the money side and the Documents or Legal agent for contract
terms. Any change to a project or order is a proposal for human approval.""",
    output_model=OperationsReport,
    tool_names=("operations_summary", "odoo_search", "propose_action", "ask_agent"),
    odoo_read=("projects", "purchase_orders", "sales_orders", "vendors", "customers"),
    odoo_write=("projects", "purchase_orders"),
    color="#fb923c",
)
