from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..agents.base import COMMON_RULES
from ..agents.ceo import CONSOLIDATION_PROMPT, PLANNING_PROMPT
from ..agents.registry import all_definitions, get_definition
from ..agents.tools import TOOLS
from ..audit import audit_user
from ..config import ANTHROPIC_MODELS, EFFORT_LEVELS, get_settings
from ..db import get_db
from ..models import Agent, AgentToolCall, Task, User
from ..providers.registry import get_provider, provider_names
from ..security import client_ip, get_current_user, require_role
from .serializers import iso, task_out, tool_call_out

router = APIRouter(prefix="/api/agents", tags=["agents"])


class AgentPatch(BaseModel):
    enabled: bool | None = None
    provider: Literal["anthropic", "openai"] | None = None
    model: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9._:\-]+$")
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None
    reset: bool = False  # clear provider/model/effort back to the system defaults


def _effective(agent: Agent) -> dict:
    s = get_settings()
    provider = agent.provider or s.default_provider
    p = get_provider(provider)
    return {
        "provider": provider,
        "model": agent.model or p.default_model(),
        "effort": agent.effort or s.llm_effort,
        "provider_configured": p.is_configured(),
    }


async def _agent_view(db: AsyncSession, agent: Agent, *, detail: bool = False) -> dict:
    d = get_definition(agent.key)
    stats = (
        await db.execute(
            select(Task.status, func.count(), func.coalesce(func.sum(Task.input_tokens + Task.output_tokens), 0))
            .where(Task.agent_key == agent.key)
            .group_by(Task.status)
        )
    ).all()
    by_status = {row[0]: row[1] for row in stats}
    out = {
        "key": agent.key,
        "name": d.name,
        "title": d.title,
        "description": d.description,
        "color": d.color,
        "enabled": agent.enabled,
        "configured": {"provider": agent.provider, "model": agent.model, "effort": agent.effort},
        "effective": _effective(agent),
        "tools": [
            {"name": n, "description": TOOLS[n].description, "sensitive": TOOLS[n].sensitive} for n in d.tool_names
        ],
        "odoo_read": list(d.odoo_read),
        "odoo_write": list(d.odoo_write),
        "can_delegate": d.can_delegate,
        "stats": {
            "tasks_total": sum(by_status.values()),
            "tasks_by_status": by_status,
            "tokens": int(sum(row[2] for row in stats)),
            "running": by_status.get("running", 0),
        },
        "updated_at": iso(agent.updated_at),
    }
    if detail:
        if agent.key == "ceo":
            out["system_prompt"] = {"planning": PLANNING_PROMPT, "consolidation": CONSOLIDATION_PROMPT}
        else:
            out["system_prompt"] = {
                "role": d.system_prompt,
                "common_rules": COMMON_RULES.replace("{finish_tool}", "submit_report"),
            }
        out["output_schema"] = d.output_model.model_json_schema()
        out["tool_schemas"] = {n: TOOLS[n].args_model.model_json_schema() for n in d.tool_names}
    return out


@router.get("")
async def list_agents(db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    rows = {a.key: a for a in (await db.execute(select(Agent))).scalars().all()}
    return [await _agent_view(db, rows[d.key]) for d in all_definitions() if d.key in rows]


@router.get("/options")
async def agent_options(_: User = Depends(get_current_user)):
    s = get_settings()
    return {
        "providers": provider_names(),
        "efforts": EFFORT_LEVELS,
        "anthropic_models": ANTHROPIC_MODELS,
        "defaults": {
            "provider": s.default_provider,
            "anthropic_model": s.anthropic_default_model,
            "openai_model": s.openai_default_model,
            "effort": s.llm_effort,
        },
    }


@router.get("/{key}")
async def get_agent(key: str, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    agent = (await db.execute(select(Agent).where(Agent.key == key))).scalar_one_or_none()
    if agent is None:
        raise HTTPException(404, "Unknown agent.")
    return await _agent_view(db, agent, detail=True)


@router.patch("/{key}")
async def update_agent(key: str, body: AgentPatch, request: Request, db: AsyncSession = Depends(get_db),
                       user: User = Depends(require_role("admin"))):
    agent = (await db.execute(select(Agent).where(Agent.key == key))).scalar_one_or_none()
    if agent is None:
        raise HTTPException(404, "Unknown agent.")
    changes = body.model_dump(exclude_unset=True, exclude={"reset"})
    if body.reset:
        agent.provider = agent.model = agent.effort = None
    if key == "ceo" and changes.get("enabled") is False:
        raise HTTPException(422, "The CEO agent cannot be disabled; it receives every request.")
    provider = changes.get("provider", agent.provider) or get_settings().default_provider
    model = changes.get("model", agent.model)
    if model and provider == "anthropic" and model not in ANTHROPIC_MODELS:
        raise HTTPException(422, f"Unknown Claude model. Choose one of: {', '.join(ANTHROPIC_MODELS)}.")
    if "provider" in changes and "model" not in changes and not body.reset:
        agent.model = None  # a model id from another provider would be invalid
    for field, value in changes.items():
        setattr(agent, field, value)
    audit_user(db, user, "agent.updated", resource_type="agent", resource_id=key,
               detail={**changes, "reset": body.reset}, ip=client_ip(request))
    await db.commit()
    await db.refresh(agent)
    return await _agent_view(db, agent, detail=True)


@router.get("/{key}/activity")
async def agent_activity(key: str, limit: int = 30, db: AsyncSession = Depends(get_db),
                         _: User = Depends(get_current_user)):
    get_definition_or_404(key)
    limit = max(1, min(limit, 100))
    tasks = (
        (await db.execute(select(Task).where(Task.agent_key == key).order_by(Task.created_at.desc()).limit(limit)))
        .scalars()
        .all()
    )
    calls = (
        (
            await db.execute(
                select(AgentToolCall).where(AgentToolCall.agent_key == key)
                .order_by(AgentToolCall.created_at.desc()).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return {"tasks": [task_out(t, full=False) for t in tasks], "tool_calls": [tool_call_out(c) for c in calls]}


def get_definition_or_404(key: str):
    try:
        return get_definition(key)
    except KeyError:
        raise HTTPException(404, "Unknown agent.") from None
