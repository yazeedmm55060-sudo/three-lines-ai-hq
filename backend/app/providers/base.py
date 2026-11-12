"""Provider-neutral LLM interface.

A provider hands out ChatSession objects. A session owns its conversation in the
provider's native format (so Claude's thinking blocks or OpenAI's tool-call messages
are replayed untouched) and exposes the same three operations to the agent loop."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    parse_error: str | None = None  # set when the provider returned unparseable arguments


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    content: str
    is_error: bool = False


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.cache_write_tokens += other.cache_write_tokens

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens + self.cache_read_tokens + self.cache_write_tokens

    def as_dict(self) -> dict[str, int]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
        }


@dataclass
class LLMTurn:
    text: str
    tool_calls: list[ToolCall]
    usage: Usage
    stop_reason: str  # end | tool_use | max_tokens | refusal
    model: str
    detail: str | None = None  # refusal explanation etc.
    request_id: str | None = None


class ProviderError(Exception):
    """A provider call failed. `retryable` tells the orchestrator whether to try again."""

    def __init__(self, message: str, *, code: str = "provider_error", retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class ProviderNotConfigured(ProviderError):
    def __init__(self, provider: str, env_var: str) -> None:
        super().__init__(
            f"The {provider} provider has no API key. Set {env_var} in ai-hq/.env and restart the backend.",
            code="not_configured",
            retryable=False,
        )


@dataclass
class ChatConfig:
    model: str
    system: str
    tools: list[ToolSpec] = field(default_factory=list)
    max_tokens: int = 16000
    effort: str | None = None


class ChatSession(ABC):
    def __init__(self, config: ChatConfig) -> None:
        self.config = config

    @abstractmethod
    def add_user_text(self, text: str) -> None: ...

    @abstractmethod
    def add_tool_results(self, results: list[ToolResult]) -> None: ...

    @abstractmethod
    async def complete(self) -> LLMTurn: ...


class LLMProvider(ABC):
    name: str
    env_var: str

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    def start_chat(self, config: ChatConfig) -> ChatSession: ...

    @abstractmethod
    async def list_models(self) -> list[str]:
        """Live model list from the provider. Doubles as a free credential check."""

    @abstractmethod
    def default_model(self) -> str: ...

    def ensure_configured(self) -> None:
        if not self.is_configured():
            raise ProviderNotConfigured(self.name, self.env_var)
