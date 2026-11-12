"""Append-only audit trail. Details are redacted before they are stored."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from .db import get_sessionmaker
from .events import bus
from .models import AuditLog, User
from .security import redact


def add_audit(
    db: AsyncSession,
    *,
    action: str,
    actor: str,
    actor_type: str = "user",
    user_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    detail: dict[str, Any] | None = None,
    ip: str | None = None,
) -> AuditLog:
    """Add an audit row to an open session (committed with the caller's transaction)."""
    row = AuditLog(
        actor_type=actor_type,
        actor=actor,
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        detail=redact(detail) if detail else None,
        ip=ip,
    )
    db.add(row)
    bus.publish("audit", action=action, actor=actor, actor_type=actor_type, resource_type=resource_type)
    return row


def audit_user(db: AsyncSession, user: User, action: str, **kw: Any) -> AuditLog:
    return add_audit(db, action=action, actor=user.username, actor_type="user", user_id=user.id, **kw)


async def audit_standalone(**kw: Any) -> None:
    """Write an audit row in its own transaction (used from background work)."""
    async with get_sessionmaker()() as db:
        add_audit(db, **kw)
        await db.commit()
