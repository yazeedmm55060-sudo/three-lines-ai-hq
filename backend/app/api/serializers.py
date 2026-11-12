"""Explicit response shapes. Nothing is serialised implicitly, so a new column can never
leak (password hashes, stored file names, credentials) by accident."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..models import (
    AgentToolCall,
    Approval,
    AuditLog,
    Conversation,
    Document,
    Message,
    Report,
    Task,
    User,
    Workflow,
    WorkflowStep,
)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def user_out(u: User) -> dict[str, Any]:
    return {
        "id": str(u.id),
        "username": u.username,
        "full_name": u.full_name,
        "role": u.role,
        "is_active": u.is_active,
        "last_login_at": iso(u.last_login_at),
        "created_at": iso(u.created_at),
    }


def conversation_out(c: Conversation) -> dict[str, Any]:
    return {"id": str(c.id), "title": c.title, "archived": c.archived,
            "created_at": iso(c.created_at), "updated_at": iso(c.updated_at)}


def message_out(m: Message) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "conversation_id": str(m.conversation_id),
        "workflow_id": str(m.workflow_id) if m.workflow_id else None,
        "role": m.role,
        "sender": m.sender,
        "content": m.content,
        "meta": m.meta,
        "created_at": iso(m.created_at),
    }


def workflow_out(w: Workflow) -> dict[str, Any]:
    return {
        "id": str(w.id),
        "conversation_id": str(w.conversation_id),
        "request": w.request,
        "status": w.status,
        "plan": w.plan,
        "final_response": w.final_response,
        "error": w.error,
        "input_tokens": w.input_tokens,
        "output_tokens": w.output_tokens,
        "cache_read_tokens": w.cache_read_tokens,
        "agent_calls": w.agent_calls,
        "created_at": iso(w.created_at),
        "started_at": iso(w.started_at),
        "finished_at": iso(w.finished_at),
    }


def task_out(t: Task, *, full: bool = True) -> dict[str, Any]:
    out = {
        "id": str(t.id),
        "workflow_id": str(t.workflow_id),
        "parent_task_id": str(t.parent_task_id) if t.parent_task_id else None,
        "key": t.key,
        "agent_key": t.agent_key,
        "origin": t.origin,
        "requested_by": t.requested_by,
        "title": t.title,
        "depends_on": t.depends_on or [],
        "depth": t.depth,
        "attempt": t.attempt,
        "status": t.status,
        "error": t.error,
        "input_tokens": t.input_tokens,
        "output_tokens": t.output_tokens,
        "created_at": iso(t.created_at),
        "started_at": iso(t.started_at),
        "finished_at": iso(t.finished_at),
    }
    if full:
        out.update({"instructions": t.instructions, "result": t.result, "validation": t.validation})
    return out


def step_out(s: WorkflowStep) -> dict[str, Any]:
    return {
        "id": str(s.id),
        "seq": s.seq,
        "node": s.node,
        "agent_key": s.agent_key,
        "task_id": str(s.task_id) if s.task_id else None,
        "status": s.status,
        "detail": s.detail,
        "input_tokens": s.input_tokens,
        "output_tokens": s.output_tokens,
        "duration_ms": s.duration_ms,
        "started_at": iso(s.started_at),
        "finished_at": iso(s.finished_at),
    }


def tool_call_out(c: AgentToolCall) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "workflow_id": str(c.workflow_id),
        "task_id": str(c.task_id) if c.task_id else None,
        "agent_key": c.agent_key,
        "tool_name": c.tool_name,
        "arguments": c.arguments,
        "result_preview": c.result_preview,
        "is_error": c.is_error,
        "duration_ms": c.duration_ms,
        "created_at": iso(c.created_at),
    }


def document_out(d: Document) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "filename": d.filename,
        "extension": d.extension,
        "size_bytes": d.size_bytes,
        "status": d.status,
        "doc_type": d.doc_type,
        "classification_method": d.classification_method,
        "classification_confidence": d.classification_confidence,
        "meta": d.meta,
        "page_count": d.page_count,
        "char_count": d.char_count,
        "chunk_count": d.chunk_count,
        "embedding_model": d.embedding_model,
        "error": d.error,
        "created_at": iso(d.created_at),
        "processed_at": iso(d.processed_at),
    }


def report_out(r: Report, *, full: bool = True) -> dict[str, Any]:
    out = {
        "id": str(r.id),
        "workflow_id": str(r.workflow_id) if r.workflow_id else None,
        "title": r.title,
        "kind": r.kind,
        "created_at": iso(r.created_at),
        "data": r.data,
    }
    if full:
        out["content"] = r.content
    else:
        out["preview"] = r.content[:240]
    return out


def approval_out(a: Approval, decided_by: str | None = None) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "workflow_id": str(a.workflow_id) if a.workflow_id else None,
        "task_id": str(a.task_id) if a.task_id else None,
        "requested_by_agent": a.requested_by_agent,
        "action_type": a.action_type,
        "title": a.title,
        "summary": a.summary,
        "payload": a.payload,
        "risk": a.risk,
        "status": a.status,
        "decided_by": decided_by,
        "decision_note": a.decision_note,
        "decided_at": iso(a.decided_at),
        "execution_result": a.execution_result,
        "created_at": iso(a.created_at),
    }


def audit_out(a: AuditLog) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "actor_type": a.actor_type,
        "actor": a.actor,
        "action": a.action,
        "resource_type": a.resource_type,
        "resource_id": a.resource_id,
        "detail": a.detail,
        "ip": a.ip,
        "created_at": iso(a.created_at),
    }
