"""Starts, tracks, cancels and finalises workflow runs."""
from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import select, update

from ..agents.base import AgentError
from ..config import get_settings
from ..db import get_sessionmaker
from ..events import bus
from ..models import Task, Workflow
from ..providers import ProviderError
from . import store
from .context import LimitExceeded, RunContext, WorkflowCancelled
from .engine import build_graph, recursion_limit

log = logging.getLogger("aihq.workflow")


@dataclass
class _Running:
    task: asyncio.Task
    ctx: RunContext


class WorkflowManager:
    def __init__(self) -> None:
        self._running: dict[uuid.UUID, _Running] = {}
        self._owners: dict[str, uuid.UUID] = {}  # workflow id -> user id, for event filtering

    def is_running(self, workflow_id: uuid.UUID) -> bool:
        return workflow_id in self._running

    def owner_of(self, workflow_id: str | None) -> uuid.UUID | None:
        return self._owners.get(workflow_id) if workflow_id else None

    @property
    def running_count(self) -> int:
        return len(self._running)

    async def start(self, *, workflow_id: uuid.UUID, conversation_id: uuid.UUID, user_id: uuid.UUID,
                    request: str) -> None:
        ctx = RunContext(
            workflow_id=workflow_id,
            user_id=user_id,
            request=request,
            settings=get_settings(),
            agent_configs=await store.load_agent_configs(),
        )
        history = await store.conversation_history(conversation_id)
        # The request itself was just stored as the last message; keep only what came before.
        if history and history[-1]["role"] == "user" and history[-1]["content"] == request[:4000]:
            history = history[:-1]
        self._owners[str(workflow_id)] = user_id
        while len(self._owners) > 1000:
            self._owners.pop(next(iter(self._owners)))
        task = asyncio.create_task(self._run(ctx, history), name=f"workflow-{workflow_id}")
        self._running[workflow_id] = _Running(task=task, ctx=ctx)

    def cancel(self, workflow_id: uuid.UUID) -> bool:
        running = self._running.get(workflow_id)
        if running is None:
            return False
        running.ctx.cancel_event.set()
        running.task.cancel()
        return True

    async def wait(self, workflow_id: uuid.UUID) -> None:
        running = self._running.get(workflow_id)
        if running is not None:
            await asyncio.gather(running.task, return_exceptions=True)

    async def shutdown(self) -> None:
        for wid in list(self._running):
            self.cancel(wid)
        await asyncio.gather(*(r.task for r in self._running.values()), return_exceptions=True)

    async def _run(self, ctx: RunContext, history: list[dict[str, str]]) -> None:
        wid = ctx.workflow_id
        status, final, error = "failed", None, None
        await store.update_workflow(wid, status="running", started_at=store.now())
        bus.publish("workflow.started", workflow_id=str(wid), request=ctx.request[:300])
        try:
            graph = build_graph(ctx)
            state = await asyncio.wait_for(
                graph.ainvoke(
                    {"request": ctx.request, "history": history},
                    config={"recursion_limit": recursion_limit(ctx)},
                ),
                timeout=ctx.settings.workflow_timeout_s,
            )
            final = state.get("final")
            status = "completed" if final else "failed"
            if not final:
                error = "The workflow ended without a final answer."
        except asyncio.TimeoutError:
            status, error = "timed_out", f"The workflow exceeded {ctx.settings.workflow_timeout_s:.0f} seconds."
        except (WorkflowCancelled, asyncio.CancelledError):
            status, error = "cancelled", "Cancelled by the user."
        except (ProviderError, AgentError, LimitExceeded) as exc:
            status, error = "failed", str(exc)
        except Exception as exc:  # includes LangGraph's recursion-limit error
            log.exception("workflow %s crashed", wid)
            status, error = "failed", f"Internal error: {type(exc).__name__}: {exc}"[:800]
        finally:
            try:
                await self._finalise(ctx, status, final, error)
            finally:
                self._running.pop(wid, None)

    async def _finalise(self, ctx: RunContext, status: str, final: str | None, error: str | None) -> None:
        wid = ctx.workflow_id
        end_state = "cancelled" if status == "cancelled" else "failed"
        async with get_sessionmaker()() as db:
            await db.execute(
                update(Task)
                .where(Task.workflow_id == wid, Task.status.in_(("pending", "running")))
                .values(status=end_state, error=error or "Workflow ended.", finished_at=store.now())
            )
            await db.commit()
        usage = ctx.usage
        await store.update_workflow(
            wid,
            status=status,
            final_response=final,
            error=error,
            finished_at=store.now(),
            input_tokens=usage.input_tokens + usage.cache_write_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            agent_calls=ctx.agent_calls,
        )
        if status == "completed" and final:
            await store.add_assistant_message(
                workflow_id=wid, content=final, meta={"usage": usage.as_dict(), "agent_calls": ctx.agent_calls}
            )
            if ctx.agent_calls > 0:
                title = ctx.request.strip().splitlines()[0][:120] or "Executive report"
                await store.save_report(
                    workflow_id=wid, user_id=ctx.user_id, title=title, kind="executive", content=final,
                    data={"usage": usage.as_dict(), "agent_calls": ctx.agent_calls},
                )
        else:
            await store.add_assistant_message(
                workflow_id=wid,
                sender="system",
                content=f"The request did not complete ({status.replace('_', ' ')}): {error}",
                meta={"error": True, "status": status},
            )
        bus.publish("workflow.finished", workflow_id=str(wid), status=status, error=error,
                    usage=usage.as_dict(), agent_calls=ctx.agent_calls)


manager = WorkflowManager()


async def recover_interrupted() -> int:
    """On startup: anything still marked running belonged to a previous process."""
    async with get_sessionmaker()() as db:
        ids = (
            (await db.execute(select(Workflow.id).where(Workflow.status.in_(("pending", "running")))))
            .scalars()
            .all()
        )
        if ids:
            await db.execute(
                update(Workflow)
                .where(Workflow.id.in_(ids))
                .values(status="failed", error="Interrupted by a backend restart.", finished_at=store.now())
            )
            await db.execute(
                update(Task)
                .where(Task.workflow_id.in_(ids), Task.status.in_(("pending", "running")))
                .values(status="failed", error="Interrupted by a backend restart.", finished_at=store.now())
            )
            await db.commit()
        return len(ids)
