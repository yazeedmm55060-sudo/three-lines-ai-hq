from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import audit_user
from ..db import get_db
from ..events import bus
from ..models import AgentToolCall, Task, User, Workflow, WorkflowStep
from ..orchestration.manager import manager
from ..security import client_ip, get_current_user, require_role
from .serializers import step_out, task_out, tool_call_out, workflow_out

router = APIRouter(prefix="/api", tags=["workflows"])


def _visible(stmt, user: User):
    return stmt if user.role == "admin" else stmt.where(Workflow.user_id == user.id)


async def _get_workflow(db: AsyncSession, workflow_id: uuid.UUID, user: User) -> Workflow:
    wf = await db.get(Workflow, workflow_id)
    if wf is None or (wf.user_id != user.id and user.role != "admin"):
        raise HTTPException(404, "Workflow not found.")
    return wf


@router.get("/workflows")
async def list_workflows(status: str | None = None, limit: int = 50, db: AsyncSession = Depends(get_db),
                         user: User = Depends(get_current_user)):
    stmt = _visible(select(Workflow), user).order_by(Workflow.created_at.desc()).limit(max(1, min(limit, 200)))
    if status:
        stmt = stmt.where(Workflow.status == status)
    rows = (await db.execute(stmt)).scalars().all()
    return [workflow_out(w) for w in rows]


@router.get("/workflows/{workflow_id}")
async def get_workflow(workflow_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                       user: User = Depends(get_current_user)):
    wf = await _get_workflow(db, workflow_id, user)
    tasks = (await db.execute(select(Task).where(Task.workflow_id == wf.id).order_by(Task.created_at))).scalars().all()
    steps = (
        (await db.execute(select(WorkflowStep).where(WorkflowStep.workflow_id == wf.id).order_by(WorkflowStep.seq)))
        .scalars()
        .all()
    )
    calls = (
        (
            await db.execute(
                select(AgentToolCall).where(AgentToolCall.workflow_id == wf.id).order_by(AgentToolCall.created_at)
            )
        )
        .scalars()
        .all()
    )
    return {
        **workflow_out(wf),
        "live": manager.is_running(wf.id),
        "tasks": [task_out(t) for t in tasks],
        "steps": [step_out(s) for s in steps],
        "tool_calls": [tool_call_out(c) for c in calls],
    }


@router.post("/workflows/{workflow_id}/cancel")
async def cancel_workflow(workflow_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db),
                          user: User = Depends(require_role("operator"))):
    wf = await _get_workflow(db, workflow_id, user)
    if wf.status not in ("pending", "running"):
        raise HTTPException(409, f"The workflow is already {wf.status.replace('_', ' ')}.")
    audit_user(db, user, "workflow.cancel_requested", resource_type="workflow", resource_id=str(wf.id),
               ip=client_ip(request))
    await db.commit()
    if not manager.cancel(wf.id):
        # Not running in this process (e.g. left over from a restart): close it directly.
        wf.status = "cancelled"
        wf.error = "Cancelled by the user."
        await db.commit()
        bus.publish("workflow.finished", workflow_id=str(wf.id), status="cancelled", error=wf.error)
    return {"ok": True}


@router.get("/tasks")
async def list_tasks(status: str | None = None, agent: str | None = None, limit: int = 100,
                     db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    stmt = (
        select(Task, Workflow.request)
        .join(Workflow, Workflow.id == Task.workflow_id)
        .order_by(Task.created_at.desc())
        .limit(max(1, min(limit, 300)))
    )
    stmt = _visible(stmt, user)
    if status:
        stmt = stmt.where(Task.status == status)
    if agent:
        stmt = stmt.where(Task.agent_key == agent)
    rows = (await db.execute(stmt)).all()
    return [{**task_out(t, full=False), "workflow_request": req[:160]} for t, req in rows]


@router.get("/tasks/{task_id}")
async def get_task(task_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(404, "Task not found.")
    await _get_workflow(db, task.workflow_id, user)
    calls = (
        (await db.execute(select(AgentToolCall).where(AgentToolCall.task_id == task.id).order_by(AgentToolCall.created_at)))
        .scalars()
        .all()
    )
    return {**task_out(task), "tool_calls": [tool_call_out(c) for c in calls]}


@router.get("/network")
async def agent_network(limit: int = 400, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """Who talked to whom: aggregated from stored tasks, so it survives restarts."""
    stmt = _visible(
        select(Task.requested_by, Task.agent_key, Task.origin, Task.status).join(Workflow, Workflow.id == Task.workflow_id),
        user,
    ).order_by(Task.created_at.desc()).limit(max(1, min(limit, 2000)))
    edges: dict[tuple[str, str], dict] = {}
    for sender, recipient, origin, status in (await db.execute(stmt)).all():
        e = edges.setdefault((sender, recipient), {"source": sender, "target": recipient, "count": 0,
                                                    "assignments": 0, "consultations": 0, "failed": 0})
        e["count"] += 1
        e["assignments" if origin == "plan" else "consultations"] += 1
        if status == "failed":
            e["failed"] += 1
    return {"edges": list(edges.values())}
