"""Odoo adapter contract and the resource catalogue shared by the mock and live adapters.

Every adapter returns records in one normalised shape per resource, so agents, the API
and the dashboards never depend on which Odoo version (or the demo data) is behind it."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Any


class OdooError(Exception):
    def __init__(self, message: str, *, code: str = "odoo_error") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ResourceSpec:
    key: str
    label: str
    model: str
    fields: dict[str, str]  # normalised name -> Odoo field
    domain: tuple = ()
    search_fields: tuple[str, ...] = ("name",)
    state_field: str | None = None
    date_field: str | None = None
    order: str = "id desc"
    writable: tuple[str, ...] = ()  # normalised fields a human-approved write may set
    value_maps: dict[str, dict[str, str]] = field(default_factory=dict)


RESOURCES: dict[str, ResourceSpec] = {
    "employees": ResourceSpec(
        key="employees",
        label="Employees",
        model="hr.employee",
        fields={
            "name": "name",
            "job_title": "job_title",
            "department": "department_id",
            "manager": "parent_id",
            "work_email": "work_email",
            "hire_date": "first_contract_date",
            "employment_type": "employee_type",
            "status": "active",
        },
        order="name asc",
        writable=("job_title", "department", "manager", "work_email"),
    ),
    "invoices": ResourceSpec(
        key="invoices",
        label="Invoices",
        model="account.move",
        domain=(("move_type", "in", ["out_invoice", "in_invoice", "out_refund", "in_refund"]),),
        fields={
            "number": "name",
            "type": "move_type",
            "partner": "partner_id",
            "date": "invoice_date",
            "due_date": "invoice_date_due",
            "amount_untaxed": "amount_untaxed",
            "amount_tax": "amount_tax",
            "amount_total": "amount_total",
            "amount_due": "amount_residual",
            "currency": "currency_id",
            "state": "state",
            "payment_state": "payment_state",
        },
        search_fields=("name", "partner_id"),
        state_field="state",
        date_field="invoice_date",
        order="invoice_date desc, id desc",
        writable=("due_date",),
        value_maps={
            "type": {
                "out_invoice": "customer_invoice",
                "in_invoice": "vendor_bill",
                "out_refund": "customer_credit_note",
                "in_refund": "vendor_credit_note",
            }
        },
    ),
    "expenses": ResourceSpec(
        key="expenses",
        label="Expenses",
        model="hr.expense",
        fields={
            "employee": "employee_id",
            "description": "name",
            "category": "product_id",
            "date": "date",
            "amount": "total_amount",
            "currency": "currency_id",
            "state": "state",
        },
        search_fields=("name", "employee_id"),
        state_field="state",
        date_field="date",
        order="date desc, id desc",
    ),
    "customers": ResourceSpec(
        key="customers",
        label="Customers",
        model="res.partner",
        domain=(("customer_rank", ">", 0),),
        fields={
            "name": "name",
            "city": "city",
            "country": "country_id",
            "email": "email",
            "phone": "phone",
            "category": "industry_id",
            "total_invoiced": "total_invoiced",
        },
        search_fields=("name", "email"),
        order="name asc",
        writable=("email", "phone", "city"),
    ),
    "vendors": ResourceSpec(
        key="vendors",
        label="Vendors",
        model="res.partner",
        domain=(("supplier_rank", ">", 0),),
        fields={
            "name": "name",
            "city": "city",
            "country": "country_id",
            "email": "email",
            "phone": "phone",
            "category": "industry_id",
        },
        search_fields=("name", "email"),
        order="name asc",
        writable=("email", "phone", "city"),
    ),
    "projects": ResourceSpec(
        key="projects",
        label="Projects",
        model="project.project",
        fields={
            "name": "name",
            "customer": "partner_id",
            "manager": "user_id",
            "start_date": "date_start",
            "deadline": "date",
            "stage": "stage_id",
        },
        search_fields=("name", "partner_id"),
        date_field="date_start",
        order="id desc",
        writable=("deadline", "manager"),
    ),
    "sales_orders": ResourceSpec(
        key="sales_orders",
        label="Sales orders",
        model="sale.order",
        fields={
            "number": "name",
            "customer": "partner_id",
            "date": "date_order",
            "amount_total": "amount_total",
            "currency": "currency_id",
            "state": "state",
        },
        search_fields=("name", "partner_id"),
        state_field="state",
        date_field="date_order",
        order="date_order desc, id desc",
    ),
    "purchase_orders": ResourceSpec(
        key="purchase_orders",
        label="Purchase orders",
        model="purchase.order",
        fields={
            "number": "name",
            "vendor": "partner_id",
            "date": "date_order",
            "expected_date": "date_planned",
            "amount_total": "amount_total",
            "currency": "currency_id",
            "state": "state",
        },
        search_fields=("name", "partner_id"),
        state_field="state",
        date_field="date_order",
        order="date_order desc, id desc",
        writable=("expected_date",),
    ),
}

RESOURCE_KEYS = tuple(RESOURCES)


def get_spec(resource: str) -> ResourceSpec:
    try:
        return RESOURCES[resource]
    except KeyError:
        raise OdooError(f"Unknown Odoo resource '{resource}'.", code="unknown_resource") from None


def validate_write(resource: str, operation: str, record_id: int | None, values: dict[str, Any]) -> None:
    """Shared guard for every write, in every adapter."""
    spec = get_spec(resource)
    if operation not in ("create", "update"):
        raise OdooError("Operation must be 'create' or 'update'.", code="bad_operation")
    if operation == "update" and not isinstance(record_id, int):
        raise OdooError("An update needs the numeric record id.", code="bad_record")
    if not values:
        raise OdooError("No values to write.", code="empty_write")
    unknown = sorted(set(values) - set(spec.writable))
    if unknown:
        raise OdooError(
            f"Fields not writable on {resource}: {', '.join(unknown)}. Writable: "
            f"{', '.join(spec.writable) or 'none'}.",
            code="field_not_writable",
        )


class OdooAdapter(ABC):
    mode: str

    @abstractmethod
    async def info(self) -> dict[str, Any]:
        """Connection status. Never includes credentials."""

    @abstractmethod
    async def search(
        self,
        resource: str,
        *,
        search: str | None = None,
        state: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]: ...

    @abstractmethod
    async def count(self, resource: str) -> int: ...

    @abstractmethod
    async def write(
        self, resource: str, operation: str, record_id: int | None, values: dict[str, Any]
    ) -> dict[str, Any]:
        """Create or update one record. Only ever called after a human approval."""
