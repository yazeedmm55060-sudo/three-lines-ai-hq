"""Short-lived database writes made while a workflow runs. Each call is its own
transaction so progress is durable and visible to the UI immediately."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from ..db import get_sessionmaker
from ..models import (
    Agent,
    AgentToolCall,
    Approval,
    Conversation,
    Message,
    Report,
    Task,
    Workflow,
    WorkflowStep,
)
from .context import AgentConfig


def now() -> datetime:
    return datetime.now(timezone.utc)


async def load_agent_configs() -> dict[str, AgentConfig]:
    async with get_sessionmaker()() as db:
        rows = (await db.execute(select(Agent))).scalars().all()
        return {
            a.key: AgentConfig(key=a.key, enabled=a.enabled, provider=a.provider, model=a.model, effort=a.effort)
            for a in rows
        }


async def update_workflow(workflow_id: uuid.UUID, **fields: Any) -> None:
    async with get_sessionmaker()() as db:
        wf = await db.get(Workflow, workflow_id)
        if wf is None:
            return
        for k, v in fields.items():
            setattr(wf, k, v)
        await db.commit()


async def create_task(
    *,
    workflow_id: uuid.UUID,
    key: str,
    agent_key: str,
    title: str,
    instructions: str,
    depends_on: list[str] | None = None,
    origin: str = "plan",
    requested_by: str = "ceo",
    parent_task_id: uuid.UUID | None = None,
    depth: int = 1,
) -> uuid.UUID:
    async with get_sessionmaker()() as db:
        task = Task(
            workflow_id=workflow_id,
            key=key,
            agent_key=agent_key,
            title=title[:300],
            instructions=instructions,
            depends_on=depends_on or [],
            origin=origin,
            requested_by=requested_by,
            parent_task_id=parent_task_id,
            depth=depth,
        )
        db.add(task)
        await db.commit()
        return task.id


async def update_task(task_id: uuid.UUID, **fields: Any) -> None:
    async with get_sessionmaker()() as db:
        task = await db.get(Task, task_id)
        if task is None:
            return
        for k, v in fields.items():
            setattr(task, k, v)
        await db.commit()


async def start_step(
    *,
    workflow_id: uuid.UUID,
    seq: int,
    node: str,
    agent_key: str | None = None,
    task_id: uuid.UUID | None = None,
    detail: dict | None = None,
) -> uuid.UUID:
    async with get_sessionmaker()() as db:
        step = WorkflowStep(
            workflow_id=workflow_id, seq=seq, node=node, agent_key=agent_key, task_id=task_id, detail=detail
        )
        db.add(step)
        await db.commit()
        return step.id


async def finish_step(
    step_id: uuid.UUID,
    *,
    status: str,
    detail: dict | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    duration_ms: int | None = None,
) -> None:
    async with get_sessionmaker()() as db:
        step = await db.get(WorkflowStep, step_id)
        if step is None:
            return
        step.status = status
        if detail is not None:
            step.detail = {**(step.detail or {}), **detail}
        step.input_tokens = input_tokens
        step.output_tokens = output_tokens
        step.duration_ms = duration_ms
        step.finished_at = now()
        await db.commit()


async def record_tool_call(
    *,
    workflow_id: uuid.UUID,
    task_id: uuid.UUID | None,
    agent_key: str,
    tool_name: str,
    arguments: dict | None,
    result_preview: str,
    is_error: bool,
    duration_ms: int,
) -> None:
    async with get_sessionmaker()() as db:
        db.add(
            AgentToolCall(
                workflow_id=workflow_id,
                task_id=task_id,
                agent_key=agent_key,
                tool_name=tool_name[:64],
                arguments=arguments,
                result_preview=result_preview,
                is_error=is_error,
                duration_ms=duration_ms,
            )
        )
        await db.commit()


async def find_pending_approval(
    *, workflow_id: uuid.UUID, agent_key: str, action_type: str, payload: dict, title: str
) -> uuid.UUID | None:
    """A pending approval this agent already filed in this workflow for the same change.

    Agents sometimes call `propose_action` twice for one change, and a retried task runs
    again from the start; without this the approver would see the same request several times.
    A change is identified by its payload; a sensitive change (no payload) also by its title."""
    async with get_sessionmaker()() as db:
        rows = (
            await db.execute(
                select(Approval).where(
                    Approval.workflow_id == workflow_id,
                    Approval.requested_by_agent == agent_key,
                    Approval.action_type == action_type,
                    Approval.status == "pending",
                )
            )
        ).scalars().all()
        for row in rows:
            if row.payload == payload and (payload or row.title == title[:300]):
                return row.id
    return None


async def create_approval(
    *,
    workflow_id: uuid.UUID,
    task_id: uuid.UUID | None,
    agent_key: str,
    action_type: str,
    title: str,
    summary: str,
    payload: dict,
    risk: str,
) -> uuid.UUID:
    async with get_sessionmaker()() as db:
        approval = Approval(
            workflow_id=workflow_id,
            task_id=task_id,
            requested_by_agent=agent_key,
            action_type=action_type,
            title=title[:300],
            summary=summary,
            payload=payload,
            risk=risk,
        )
        db.add(approval)
        await db.commit()
        return approval.id


async def add_assistant_message(
    *, workflow_id: uuid.UUID, content: str, meta: dict | None = None, sender: str = "ceo"
) -> None:
    async with get_sessionmaker()() as db:
        wf = await db.get(Workflow, workflow_id)
        if wf is None:
            return
        db.add(
            Message(
                conversation_id=wf.conversation_id,
                workflow_id=workflow_id,
                role="assistant",
                sender=sender,
                content=content,
                meta=meta,
            )
        )
        conv = await db.get(Conversation, wf.conversation_id)
        if conv is not None:
            conv.updated_at = now()
        await db.commit()


async def save_report(
    *, workflow_id: uuid.UUID, user_id: uuid.UUID, title: str, kind: str, content: str, data: dict | None
) -> uuid.UUID:
    async with get_sessionmaker()() as db:
        report = Report(
            workflow_id=workflow_id, created_by=user_id, title=title[:300], kind=kind, content=content, data=data
        )
        db.add(report)
        await db.commit()
        return report.id


async def conversation_history(conversation_id: uuid.UUID, limit: int = 8) -> list[dict[str, str]]:
    async with get_sessionmaker()() as db:
        rows = (
            (
                await db.execute(
                    select(Message)
                    .where(Message.conversation_id == conversation_id)
                    .order_by(Message.created_at.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
    return [{"role": m.role, "content": m.content[:4000]} for m in reversed(rows)]
