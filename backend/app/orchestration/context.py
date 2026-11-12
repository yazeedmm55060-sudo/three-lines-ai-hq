"""Per-workflow run context: the guard rails every agent call passes through."""
from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from ..config import Settings
from ..providers.base import Usage


class WorkflowCancelled(Exception):
    """The user cancelled the workflow."""


class LimitExceeded(Exception):
    """A guard rail (depth, agent-call count, token budget) stopped the run."""


@dataclass
class AgentConfig:
    key: str
    enabled: bool = True
    provider: str | None = None
    model: str | None = None
    effort: str | None = None


@dataclass
class RunContext:
    workflow_id: uuid.UUID
    user_id: uuid.UUID
    request: str
    settings: Settings
    agent_configs: dict[str, AgentConfig]
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    usage: Usage = field(default_factory=Usage)
    agent_calls: int = 0
    _seq: int = 0
    # Set by the engine: runs another agent on behalf of a calling agent.
    delegate: Callable[["AgentRun", str, str], Awaitable[dict[str, Any]]] | None = None

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise WorkflowCancelled()

    def charge(self, usage: Usage) -> None:
        self.usage.add(usage)
        if self.usage.total > self.settings.workflow_token_budget:
            raise LimitExceeded(
                f"Token budget of {self.settings.workflow_token_budget:,} for this workflow is used up."
            )

    def reserve_agent_call(self) -> None:
        if self.agent_calls >= self.settings.max_agent_calls:
            raise LimitExceeded(
                f"This workflow already made {self.agent_calls} agent calls (limit "
                f"{self.settings.max_agent_calls})."
            )
        self.agent_calls += 1

    def next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def enabled_agents(self) -> list[str]:
        return [k for k, c in self.agent_configs.items() if c.enabled]


@dataclass
class AgentRun:
    """State of one agent execution inside a workflow."""

    ctx: RunContext
    agent_key: str
    task_id: uuid.UUID | None
    depth: int = 1
    chain: tuple[str, ...] = ()  # agents currently on the call stack, outermost first
    usage: Usage = field(default_factory=Usage)
    retrieved_chunks: dict[str, dict[str, Any]] = field(default_factory=dict)
    data_sources: set[str] = field(default_factory=set)
    approvals: list[str] = field(default_factory=list)
    tool_calls: int = 0
    model_used: str | None = None
