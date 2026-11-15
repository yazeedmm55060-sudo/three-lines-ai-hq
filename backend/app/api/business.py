"""Odoo integration endpoints, the business summaries and the executive dashboard."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import audit_user
from ..config import get_settings
from ..db import get_db
from ..models import Approval, Document, SystemSetting, Task, User, Workflow
from ..odoo import service as odoo_service
from ..odoo.base import RESOURCES, OdooError
from ..orchestration.manager import manager
from ..providers.registry import any_provider_configured
from ..security import client_ip, get_current_user, require_role
from .serializers import iso

router = APIRouter(prefix="/api", tags=["business"])


def _odoo_http(exc: OdooError) -> HTTPException:
    return HTTPException(502 if exc.code in ("unreachable", "fault", "auth") else 422, str(exc))


class ModeBody(BaseModel):
    mode: Literal["mock", "live"]


@router.get("/odoo/status")
async def odoo_status(_: User = Depends(get_current_user)):
    s = get_settings()
    try:
        info = await odoo_service.get_adapter().info()
    except OdooError as exc:
        info = {"mode": odoo_service.current_mode(), "connected": False, "error": str(exc)}
    counts = {}
    if info.get("connected"):
        for key in RESOURCES:
            try:
                counts[key] = await odoo_service.get_adapter().count(key)
            except OdooError as exc:
                counts[key] = None
                info.setdefault("warnings", []).append(f"{key}: {exc}")
    return {
        **info,
        "configured_mode": s.odoo_mode,
        "writes_enabled": s.odoo_allow_write,
        # Presence flags only. The URL, database, user and key never leave the backend.
        "live_settings_present": {
            "ODOO_URL": bool(s.odoo_url),
            "ODOO_DB": bool(s.odoo_db),
            "ODOO_USERNAME": bool(s.odoo_username),
            "ODOO_API_KEY": s.odoo_api_key is not None,
        },
        "resources": [
            {"key": spec.key, "label": spec.label, "model": spec.model, "fields": list(spec.fields),
             "writable": list(spec.writable), "count": counts.get(spec.key)}
            for spec in RESOURCES.values()
        ],
    }


@router.post("/odoo/mode")
async def set_odoo_mode(body: ModeBody, request: Request, db: AsyncSession = Depends(get_db),
                        user: User = Depends(require_role("admin"))):
    if body.mode == "live":
        s = get_settings()
        if not (s.odoo_url and s.odoo_db and s.odoo_username and s.odoo_api_key):
            raise HTTPException(
                422, "Live mode needs ODOO_URL, ODOO_DB, ODOO_USERNAME and ODOO_API_KEY in ai-hq/.env first."
            )
    odoo_service.set_mode(body.mode)
    row = await db.get(SystemSetting, "odoo_mode")
    if row is None:
        db.add(SystemSetting(key="odoo_mode", value={"mode": body.mode}, updated_by=user.username))
    else:
        row.value = {"mode": body.mode}
        row.updated_by = user.username
    audit_user(db, user, "odoo.mode_changed", resource_type="odoo", detail={"mode": body.mode}, ip=client_ip(request))
    await db.commit()
    return {"mode": body.mode}


@router.post("/odoo/test")
async def test_odoo(request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(require_role("admin"))):
    """Really contacts the configured server (live) or reports the demo adapter (mock)."""
    try:
        info = await odoo_service.get_adapter().info()
    except OdooError as exc:
        info = {"mode": odoo_service.current_mode(), "connected": False, "error": str(exc)}
    audit_user(db, user, "odoo.connection_tested", resource_type="odoo",
               detail={"connected": info.get("connected"), "mode": info.get("mode")}, ip=client_ip(request))
    await db.commit()
    return info


@router.get("/odoo/{resource}")
async def odoo_records(resource: str, search: str | None = None, state: str | None = None, limit: int = 50,
                       offset: int = 0, _: User = Depends(get_current_user)):
    if resource not in RESOURCES:
        raise HTTPException(404, "Unknown Odoo resource.")
    try:
        adapter = odoo_service.get_adapter()
        rows = await adapter.search(resource, search=(search or None), state=(state or None),
                                    limit=max(1, min(limit, 200)), offset=max(0, offset))
        total = await adapter.count(resource)
    except OdooError as exc:
        raise _odoo_http(exc) from exc
    return {"resource": resource, "mode": odoo_service.current_mode(), "total": total, "records": rows}


@router.get("/finance/summary")
async def finance(_: User = Depends(get_current_user)):
    try:
        return await odoo_service.finance_summary()
    except OdooError as exc:
        raise _odoo_http(exc) from exc


@router.get("/hr/summary")
async def hr(_: User = Depends(get_current_user)):
    try:
        return await odoo_service.hr_summary()
    except OdooError as exc:
        raise _odoo_http(exc) from exc


@router.get("/operations/summary")
async def operations(_: User = Depends(get_current_user)):
    try:
        return await odoo_service.operations_summary()
    except OdooError as exc:
        raise _odoo_http(exc) from exc


@router.get("/status")
async def status_bar(db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    """Cheap status for the navigation bar on every page. Never touches Odoo."""
    pending = (
        await db.execute(select(func.count()).select_from(Approval).where(Approval.status == "pending"))
    ).scalar_one()
    return {
        "provider_ready": any_provider_configured(),
        "odoo_mode": odoo_service.current_mode(),
        "pending_approvals": pending,
        "running_workflows": manager.running_count,
    }


@router.get("/dashboard")
async def dashboard(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=14)
    wf_scope = select(Workflow) if user.role == "admin" else select(Workflow).where(Workflow.user_id == user.id)
    wf = wf_scope.subquery()
    wf_counts = dict((await db.execute(select(wf.c.status, func.count()).group_by(wf.c.status))).all())
    tokens = (
        await db.execute(select(func.coalesce(func.sum(wf.c.input_tokens), 0), func.coalesce(func.sum(wf.c.output_tokens), 0),
                                func.coalesce(func.sum(wf.c.cache_read_tokens), 0)))
    ).one()
    task_counts = dict(
        (await db.execute(select(Task.status, func.count()).join(wf, wf.c.id == Task.workflow_id).group_by(Task.status))).all()
    )
    by_agent = (
        await db.execute(
            select(Task.agent_key, func.count(), func.coalesce(func.sum(Task.input_tokens + Task.output_tokens), 0))
            .join(wf, wf.c.id == Task.workflow_id).group_by(Task.agent_key)
        )
    ).all()
    recent_rows = (
        (await db.execute(wf_scope.where(Workflow.created_at >= since).order_by(Workflow.created_at.desc()).limit(500)))
        .scalars().all()
    )
    days = [(date.today() - timedelta(days=i)).isoformat() for i in range(13, -1, -1)]
    series = {d: {"day": d, "workflows": 0, "tokens": 0} for d in days}
    for w in recent_rows:
        d = (w.created_at if w.created_at.tzinfo else w.created_at.replace(tzinfo=timezone.utc)).astimezone().date().isoformat()
        if d in series:
            series[d]["workflows"] += 1
            series[d]["tokens"] += w.input_tokens + w.output_tokens + w.cache_read_tokens
    docs = dict((await db.execute(select(Document.status, func.count()).group_by(Document.status))).all())
    pending_approvals = (
        await db.execute(select(func.count()).select_from(Approval).where(Approval.status == "pending"))
    ).scalar_one()
    try:
        fin = await odoo_service.finance_summary()
        finance_card = {k: fin[k] for k in ("receivables_open", "receivables_overdue", "payables_open", "currency", "source")}
        finance_card["monthly"] = fin["monthly"]
    except OdooError as exc:
        finance_card = {"error": str(exc)}
    return {
        "provider_ready": any_provider_configured(),
        "odoo_mode": odoo_service.current_mode(),
        "workflows": {"by_status": wf_counts, "total": sum(wf_counts.values()), "running_now": manager.running_count},
        "tasks": {"by_status": task_counts, "total": sum(task_counts.values())},
        "tokens": {"input": int(tokens[0]), "output": int(tokens[1]), "cache_read": int(tokens[2])},
        "by_agent": [{"agent": a, "tasks": c, "tokens": int(t)} for a, c, t in by_agent],
        "activity": list(series.values()),
        "documents": {"by_status": docs, "total": sum(docs.values())},
        "pending_approvals": pending_approvals,
        "finance": finance_card,
        "recent_workflows": [
            {"id": str(w.id), "request": w.request[:140], "status": w.status,
             "created_at": iso(w.created_at), "agent_calls": w.agent_calls}
            for w in recent_rows[:6]
        ],
    }
