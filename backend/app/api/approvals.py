"""Human approval centre. Agents can only *propose*; a person with the admin role decides,
and only then (and only if Odoo writes are enabled) is anything executed."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import audit_user
from ..config import get_settings
from ..db import get_db
from ..events import bus
from ..models import Approval, User
from ..odoo import service as odoo_service
from ..odoo.base import OdooError
from ..security import client_ip, get_current_user, require_role
from .serializers import approval_out

router = APIRouter(prefix="/api/approvals", tags=["approvals"])
log = logging.getLogger("aihq.approvals")


class Decision(BaseModel):
    note: str = Field(default="", max_length=2000)


async def _names(db: AsyncSession, approvals: list[Approval]) -> dict[uuid.UUID, str]:
    ids = {a.decided_by for a in approvals if a.decided_by}
    if not ids:
        return {}
    rows = (await db.execute(select(User.id, User.username).where(User.id.in_(ids)))).all()
    return dict(rows)


@router.get("")
async def list_approvals(status: str | None = None, db: AsyncSession = Depends(get_db),
                         _: User = Depends(get_current_user)):
    stmt = select(Approval).order_by(Approval.created_at.desc()).limit(200)
    if status:
        stmt = stmt.where(Approval.status == status)
    rows = (await db.execute(stmt)).scalars().all()
    names = await _names(db, list(rows))
    counts = dict((await db.execute(select(Approval.status, func.count()).group_by(Approval.status))).all())
    return {
        "approvals": [approval_out(a, names.get(a.decided_by)) for a in rows],
        "counts": counts,
        "odoo_writes_enabled": get_settings().odoo_allow_write,
        "odoo_mode": odoo_service.current_mode(),
    }


async def _claim(db: AsyncSession, approval_id: uuid.UUID, new_status: str, user: User, note: str) -> Approval:
    """Move a pending request to its decision in one conditional UPDATE.

    Two clicks (or two administrators) at the same moment both saw 'pending' with a read-then-write,
    so an approved Odoo change could be executed twice. Only the request whose UPDATE matches
    status='pending' wins; the other gets 409."""
    claimed = await db.execute(
        update(Approval)
        .where(Approval.id == approval_id, Approval.status == "pending")
        .values(status=new_status, decided_by=user.id, decision_note=note.strip() or None,
                decided_at=datetime.now(timezone.utc))
    )
    if claimed.rowcount != 1:
        await db.rollback()
        current = await db.get(Approval, approval_id)
        if current is None:
            raise HTTPException(404, "Approval request not found.")
        raise HTTPException(409, f"This request was already {current.status}.")
    approval = await db.get(Approval, approval_id, populate_existing=True)
    assert approval is not None
    return approval


@router.post("/{approval_id}/approve")
async def approve(approval_id: uuid.UUID, body: Decision, request: Request, db: AsyncSession = Depends(get_db),
                  user: User = Depends(require_role("admin"))):
    approval = await _claim(db, approval_id, "approved", user, body.note)
    audit_user(db, user, "approval.approved", resource_type="approval", resource_id=str(approval.id),
               detail={"action_type": approval.action_type, "title": approval.title}, ip=client_ip(request))
    await db.commit()  # the decision is durable before anything is executed

    if approval.action_type == "odoo_write":
        payload = approval.payload or {}
        if not get_settings().odoo_allow_write:
            approval.execution_result = {
                "executed": False,
                "reason": "Approved, but Odoo is in read-only mode (ODOO_ALLOW_WRITE=false). Nothing was written.",
            }
        else:
            try:
                result = await odoo_service.get_adapter().write(
                    payload.get("resource", ""), payload.get("operation", ""), payload.get("record_id"),
                    payload.get("values") or {},
                )
                approval.status = "executed"
                approval.execution_result = {"executed": True, "mode": odoo_service.current_mode(), **result}
            except OdooError as exc:
                approval.status = "failed"
                approval.execution_result = {"executed": False, "reason": str(exc)}
            except Exception as exc:  # never leave an approved request without an outcome
                log.exception("approval %s execution crashed", approval.id)
                approval.status = "failed"
                approval.execution_result = {"executed": False,
                                             "reason": f"Unexpected error: {type(exc).__name__}: {exc}"[:500]}
        audit_user(db, user, "approval.execution", resource_type="approval", resource_id=str(approval.id),
                   detail={"status": approval.status, "result": approval.execution_result}, ip=client_ip(request))
    else:
        approval.execution_result = {
            "executed": False,
            "reason": "Recorded as approved. This system does not carry out payments or other external "
                      "actions itself; perform it in the source system.",
        }
    await db.commit()
    bus.publish("approval.decided", approval_id=str(approval.id), status=approval.status, by=user.username)
    return approval_out(approval, user.username)


@router.post("/{approval_id}/reject")
async def reject(approval_id: uuid.UUID, body: Decision, request: Request, db: AsyncSession = Depends(get_db),
                 user: User = Depends(require_role("admin"))):
    approval = await _claim(db, approval_id, "rejected", user, body.note)
    audit_user(db, user, "approval.rejected", resource_type="approval", resource_id=str(approval.id),
               detail={"action_type": approval.action_type, "title": approval.title}, ip=client_ip(request))
    await db.commit()
    bus.publish("approval.decided", approval_id=str(approval.id), status="rejected", by=user.username)
    return approval_out(approval, user.username)
