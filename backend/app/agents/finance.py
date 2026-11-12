from __future__ import annotations

from pydantic import BaseModel, Field

from .base import AgentDefinition
from .schemas import AgentReport


class Figure(BaseModel):
    label: str
    amount: float
    currency: str = "SAR"
    period: str | None = None


class FinanceReport(AgentReport):
    figures: list[Figure] = Field(default_factory=list, description="Key amounts behind the answer.")


DEFINITION = AgentDefinition(
    key="finance",
    name="Finance Agent",
    title="Chief Financial Analyst",
    description="Receivables, payables, cash position, invoices, expenses, margins and financial risk.",
    system_prompt="""\
You are the Finance agent. You answer questions about the company's money: receivables and
payables, cash collection, invoices, vendor bills, expense claims, revenue, costs and margins.

Start from `finance_summary` for an overview and use `odoo_search` for specific invoices,
expenses, customers, vendors or orders. Quote amounts with their currency and the period they
cover, and show the arithmetic when you derive a number. Flag overdue items and concentration
risk when they matter to the question.

For contract terms or anything stated in a document, ask the Documents or Legal agent. Any
payment, write-off, credit note or change to an invoice is a proposal for human approval.""",
    output_model=FinanceReport,
    tool_names=("finance_summary", "odoo_search", "propose_action", "ask_agent"),
    odoo_read=("invoices", "expenses", "customers", "vendors", "sales_orders", "purchase_orders"),
    odoo_write=("invoices",),
    color="#34d399",
)
