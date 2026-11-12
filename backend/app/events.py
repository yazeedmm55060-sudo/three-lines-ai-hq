"""In-process event bus feeding the WebSocket. Publishers never block: a slow client
loses its oldest events instead of stalling a workflow."""
from __future__ import annotations

import asyncio
import itertools
from collections import deque
from datetime import datetime, timezone
from typing import Any


class EventBus:
    def __init__(self, history: int = 300, queue_size: int = 500) -> None:
        self._subscribers: set[asyncio.Queue] = set()
        self._history: deque[dict] = deque(maxlen=history)
        self._queue_size = queue_size
        self._seq = itertools.count(1)

    def publish(self, type_: str, **payload: Any) -> dict:
        event = {
            "seq": next(self._seq),
            "type": type_,
            "ts": datetime.now(timezone.utc).isoformat(),
            **payload,
        }
        self._history.append(event)
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:  # pragma: no cover
                    pass
            q.put_nowait(event)
        return event

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=self._queue_size)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    def recent(self, limit: int = 100) -> list[dict]:
        return list(self._history)[-limit:]

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)


bus = EventBus()
