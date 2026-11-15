"""System settings, provider checks, local users, audit trail and reports."""
from __future__ import annotations

import uuid
from urllib.parse import urlparse
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import audit_user
from ..config import ANTHROPIC_MODELS, get_settings
from ..db import get_db
from ..documents.embeddings import get_embedder
from ..models import AuditLog, Report, User
from ..odoo import service as odoo_service
from ..providers import ProviderError
from ..providers.registry import get_provider, provider_names
from ..security import client_ip, get_current_user, hash_password, require_role, validate_new_password
from .auth import USERNAME_PATTERN
from .serializers import audit_out, report_out, user_out

router = APIRouter(prefix="/api", tags=["admin"])


@router.get("/settings")
async def get_system_settings(db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    """Everything the UI may know about configuration. Secrets appear only as 'configured' flags."""
    s = get_settings()
    return {
        "environment": s.environment,
        "database": "postgresql" if not s.is_sqlite else "sqlite (development fallback)",
        "providers": [
            {
                "name": name,
                "configured": get_provider(name).is_configured(),
                "env_var": get_provider(name).env_var,
                "default_model": get_provider(name).default_model(),
                "is_default": name == s.default_provider,
                # Host only (never a key): shows which service an OpenAI-compatible key talks to.
                "endpoint": (urlparse(s.openai_base_url.strip()).hostname or s.openai_base_url.strip()) if name == "openai" and s.openai_base_url.strip() else None,
            }
            for name in provider_names()
        ],
        "llm": {"effort": s.llm_effort, "max_tokens": s.llm_max_tokens, "request_timeout_s": s.llm_request_timeout_s,
                "anthropic_models": ANTHROPIC_MODELS, "refusal_fallback": s.anthropic_refusal_fallback},
        "orchestration": {
            "max_agent_depth": s.max_agent_depth,
            "max_agent_calls": s.max_agent_calls,
            "max_subtasks": s.max_subtasks,
            "max_tool_rounds": s.max_tool_rounds,
            "max_parallel_agents": s.max_parallel_agents,
            "max_retries": s.max_retries,
            "agent_timeout_s": s.agent_timeout_s,
            "workflow_timeout_s": s.workflow_timeout_s,
            "workflow_token_budget": s.workflow_token_budget,
        },
        "documents": {"embedding_provider": s.embedding_provider, "embedding_model": get_embedder().model_id,
                      "embedding_idle_s": s.local_embedding_idle_s,
                      "max_upload_mb": s.max_upload_mb, "chunk_chars": s.chunk_chars, "chunk_overlap": s.chunk_overlap},
        "odoo": {"mode": odoo_service.current_mode(), "writes_enabled": s.odoo_allow_write},
        "session_minutes": s.session_minutes,
        "note": "These values come from ai-hq/.env. Edit that file and restart the backend to change them.",
    }


@router.post("/settings/providers/{name}/test")
async def test_provider(name: str, request: Request, db: AsyncSession = Depends(get_db),
                        user: User = Depends(require_role("admin"))):
    """A real call to the provider's model-list endpoint: verifies the key without spending tokens."""
    if name not in provider_names():
        raise HTTPException(404, "Unknown provider.")
    provider = get_provider(name)
    if not provider.is_configured():
        result = {"ok": False, "error": f"{provider.env_var} is not set in ai-hq/.env."}
    else:
        try:
            models = await provider.list_models()
            result = {"ok": True, "model_count": len(models), "models": models[:60]}
        except ProviderError as exc:
            result = {"ok": False, "error": str(exc), "code": exc.code}
    audit_user(db, user, "provider.tested", resource_type="provider", resource_id=name,
               detail={"ok": result["ok"]}, ip=client_ip(request))
    await db.commit()
    return result


# ------------------------------------------------------------------------- users
class UserCreate(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    full_name: str = Field(default="", max_length=128)
    password: str = Field(min_length=1, max_length=256)
    role: Literal["viewer", "operator", "admin"] = "operator"


class UserPatch(BaseModel):
    full_name: str | None = Field(default=None, max_length=128)
    role: Literal["viewer", "operator", "admin"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=1, max_length=256)


@router.get("/users")
async def list_users(db: AsyncSession = Depends(get_db), _: User = Depends(require_role("admin"))):
    rows = (await db.execute(select(User).order_by(User.created_at))).scalars().all()
    return [user_out(u) for u in rows]


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, request: Request, db: AsyncSession = Depends(get_db),
                      admin: User = Depends(require_role("admin"))):
    username = body.username.lower()
    if (await db.execute(select(User.id).where(User.username == username))).first():
        raise HTTPException(409, "That username is already taken.")
    validate_new_password(body.password)
    user = User(username=username, full_name=body.full_name.strip(), password_hash=hash_password(body.password),
                role=body.role)
    db.add(user)
    await db.flush()
    audit_user(db, admin, "user.created", resource_type="user", resource_id=str(user.id),
               detail={"username": username, "role": body.role}, ip=client_ip(request))
    await db.commit()
    return user_out(user)


@router.patch("/users/{user_id}")
async def update_user(user_id: uuid.UUID, body: UserPatch, request: Request, db: AsyncSession = Depends(get_db),
                      admin: User = Depends(require_role("admin"))):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found.")
    changes = body.model_dump(exclude_unset=True)
    demoting = (changes.get("role") not in (None, "admin")) or changes.get("is_active") is False
    if user.id == admin.id and demoting:
        # One click would sign the administrator out of everything they are using right now.
        raise HTTPException(409, "You cannot disable your own account or remove your own admin role.")
    if user.role == "admin" and demoting:
        admins = (
            await db.execute(select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True)))
        ).scalar_one()
        if admins <= 1:
            raise HTTPException(409, "This is the last active administrator; it cannot be demoted or disabled.")
    if "password" in changes and changes["password"]:
        validate_new_password(changes["password"])
        user.password_hash = hash_password(changes["password"])
    for field in ("full_name", "role", "is_active"):
        if field in changes and changes[field] is not None:
            setattr(user, field, changes[field])
    audit_user(db, admin, "user.updated", resource_type="user", resource_id=str(user.id),
               detail={k: ("***" if k == "password" else v) for k, v in changes.items()}, ip=client_ip(request))
    await db.commit()
    return user_out(user)


# ------------------------------------------------------------------------- audit
@router.get("/audit")
async def list_audit(action: str | None = None, limit: int = 100, db: AsyncSession = Depends(get_db),
                     _: User = Depends(require_role("admin"))):
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(max(1, min(limit, 500)))
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{action}%"))
    rows = (await db.execute(stmt)).scalars().all()
    return [audit_out(a) for a in rows]


# ------------------------------------------------------------------------- reports
def _report_scope(stmt, user: User):
    return stmt if user.role == "admin" else stmt.where(Report.created_by == user.id)


@router.get("/reports")
async def list_reports(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    rows = (await db.execute(_report_scope(select(Report), user).order_by(Report.created_at.desc()).limit(100))).scalars().all()
    return [report_out(r, full=False) for r in rows]


async def _get_report(db: AsyncSession, report_id: uuid.UUID, user: User) -> Report:
    report = await db.get(Report, report_id)
    if report is None or (report.created_by != user.id and user.role != "admin"):
        raise HTTPException(404, "Report not found.")
    return report


@router.get("/reports/{report_id}")
async def get_report(report_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return report_out(await _get_report(db, report_id, user))


@router.get("/reports/{report_id}/download", response_class=PlainTextResponse)
async def download_report(report_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                          user: User = Depends(get_current_user)):
    report = await _get_report(db, report_id, user)
    body = f"# {report.title}\n\n_Generated {report.created_at.date().isoformat()} by THREE LINES AI HQ_\n\n{report.content}\n"
    return PlainTextResponse(
        body, media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="report-{report.id}.md"'},
    )


@router.delete("/reports/{report_id}")
async def delete_report(report_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db),
                        user: User = Depends(require_role("operator"))):
    report = await _get_report(db, report_id, user)
    audit_user(db, user, "report.deleted", resource_type="report", resource_id=str(report.id),
               detail={"title": report.title}, ip=client_ip(request))
    await db.delete(report)
    await db.commit()
    return {"ok": True}
