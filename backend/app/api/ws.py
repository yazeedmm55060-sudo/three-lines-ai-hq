"""Real-time event stream. Authenticated by the session cookie; the Origin is checked;
a user only receives events of their own workflows (administrators see all)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..db import get_sessionmaker
from ..events import bus
from ..models import User
from ..orchestration.manager import manager
from ..security import websocket_user

router = APIRouter()

PUBLIC_TYPES = {"document.status", "approval.created", "approval.decided"}


def _visible(event: dict, user: User) -> bool:
    if user.role == "admin":
        return True
    if event["type"] == "audit":
        return False
    wid = event.get("workflow_id")
    if wid is None:
        return event["type"] in PUBLIC_TYPES
    owner = manager.owner_of(wid)
    return owner is not None and owner == user.id


@router.websocket("/ws")
async def events_socket(ws: WebSocket) -> None:
    async with get_sessionmaker()() as db:
        user = await websocket_user(ws, db)
    if user is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    queue = bus.subscribe()
    try:
        await ws.send_json({"type": "hello", "user": user.username,
                            "recent": [e for e in bus.recent(150) if _visible(e, user)]})

        async def pump() -> None:
            while True:
                event = await queue.get()
                if _visible(event, user):
                    await ws.send_json(event)

        async def listen() -> None:
            while True:
                message = await ws.receive_text()
                if message == "ping":
                    await ws.send_json({"type": "pong"})

        pump_task = asyncio.create_task(pump())
        listen_task = asyncio.create_task(listen())
        done, pending = await asyncio.wait({pump_task, listen_task}, return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()
        for t in done:
            exc = t.exception()
            if exc and not isinstance(exc, WebSocketDisconnect):
                raise exc
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.unsubscribe(queue)
