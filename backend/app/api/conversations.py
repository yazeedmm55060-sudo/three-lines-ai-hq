from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import audit_user
from ..config import get_settings
from ..db import get_db
from ..models import Agent, Conversation, Message, User, Workflow
from ..orchestration.manager import manager
from ..providers.registry import get_provider
from ..security import client_ip, get_current_user, require_role
from .serializers import conversation_out, message_out, workflow_out

router = APIRouter(prefix="/api/conversations", tags=["conversations"])

MAX_CONCURRENT_WORKFLOWS = 4


DEFAULT_TITLES = {"New conversation", "محادثة جديدة"}


class ConversationCreate(BaseModel):
    title: str = Field(default="New conversation", min_length=1, max_length=200)


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)


async def _own_conversation(db: AsyncSession, conversation_id: uuid.UUID, user: User) -> Conversation:
    conv = await db.get(Conversation, conversation_id)
    if conv is None or (conv.user_id != user.id and user.role != "admin"):
        raise HTTPException(404, "Conversation not found.")
    return conv


@router.get("")
async def list_conversations(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    rows = (
        (
            await db.execute(
                select(Conversation)
                .where(Conversation.user_id == user.id, Conversation.archived.is_(False))
                .order_by(Conversation.updated_at.desc())
                .limit(100)
            )
        )
        .scalars()
        .all()
    )
    return [conversation_out(c) for c in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_conversation(body: ConversationCreate, db: AsyncSession = Depends(get_db),
                              user: User = Depends(require_role("operator"))):
    conv = Conversation(user_id=user.id, title=body.title.strip())
    db.add(conv)
    await db.commit()
    return conversation_out(conv)


@router.get("/{conversation_id}")
async def get_conversation(conversation_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                           user: User = Depends(get_current_user)):
    conv = await _own_conversation(db, conversation_id, user)
    messages = (
        (await db.execute(select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)))
        .scalars()
        .all()
    )
    active = (
        (
            await db.execute(
                select(Workflow)
                .where(Workflow.conversation_id == conv.id, Workflow.status.in_(("pending", "running")))
                .order_by(Workflow.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    return {
        **conversation_out(conv),
        "messages": [message_out(m) for m in messages],
        "active_workflow": workflow_out(active) if active else None,
    }


@router.delete("/{conversation_id}")
async def archive_conversation(conversation_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db),
                               user: User = Depends(require_role("operator"))):
    conv = await _own_conversation(db, conversation_id, user)
    conv.archived = True
    audit_user(db, user, "conversation.archived", resource_type="conversation", resource_id=str(conv.id),
               ip=client_ip(request))
    await db.commit()
    return {"ok": True}


@router.post("/{conversation_id}/messages", status_code=status.HTTP_202_ACCEPTED)
async def send_message(conversation_id: uuid.UUID, body: MessageCreate, request: Request,
                       db: AsyncSession = Depends(get_db), user: User = Depends(require_role("operator"))):
    """Store the user's message and start a CEO-led workflow for it."""
    conv = await _own_conversation(db, conversation_id, user)
    content = body.content.strip()
    if not content:
        raise HTTPException(422, "The message is empty.")

    ceo = (await db.execute(select(Agent).where(Agent.key == "ceo"))).scalar_one_or_none()
    provider_name = (ceo.provider if ceo else None) or get_settings().default_provider
    provider = get_provider(provider_name)
    if not provider.is_configured():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"No API key for the {provider_name} provider. Add {provider.env_var} to ai-hq/.env and restart the "
            "backend. The system does not generate placeholder answers.",
        )
    busy = (
        await db.execute(
            select(Workflow.id).where(Workflow.conversation_id == conv.id, Workflow.status.in_(("pending", "running")))
        )
    ).first()
    if busy:
        raise HTTPException(409, "This conversation already has a request in progress. Wait for it or cancel it.")
    if manager.running_count >= MAX_CONCURRENT_WORKFLOWS:
        raise HTTPException(429, "Too many workflows are running. Wait for one to finish.")

    message = Message(conversation_id=conv.id, role="user", sender=user.username, content=content)
    workflow = Workflow(conversation_id=conv.id, user_id=user.id, request=content, status="pending")
    db.add_all([message, workflow])
    # The default title, in either interface language, is replaced by the first request.
    if conv.title in DEFAULT_TITLES:
        conv.title = content.splitlines()[0][:80]
    await db.flush()
    message.workflow_id = workflow.id
    audit_user(db, user, "workflow.started", resource_type="workflow", resource_id=str(workflow.id),
               detail={"conversation_id": str(conv.id), "chars": len(content)}, ip=client_ip(request))
    await db.commit()
    await manager.start(workflow_id=workflow.id, conversation_id=conv.id, user_id=user.id, request=content)
    return {"message": message_out(message), "workflow": workflow_out(workflow)}
