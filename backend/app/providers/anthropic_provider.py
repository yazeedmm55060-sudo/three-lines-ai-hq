"""Anthropic Claude provider, built on the official `anthropic` SDK."""
from __future__ import annotations

from typing import Any

import anthropic

from ..config import ANTHROPIC_FALLBACK_MODELS, get_settings
from .base import (
    ChatConfig,
    ChatSession,
    LLMProvider,
    LLMTurn,
    ProviderError,
    ToolCall,
    ToolResult,
    Usage,
)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


def _map_error(exc: Exception) -> ProviderError:
    # Most specific first: retryable (429, 5xx, network) vs. not (auth, 400, 404).
    if isinstance(exc, anthropic.AuthenticationError):
        return ProviderError("Anthropic rejected the API key.", code="auth", retryable=False)
    if isinstance(exc, anthropic.PermissionDeniedError):
        return ProviderError("The Anthropic API key lacks permission for this request.", code="permission")
    if isinstance(exc, anthropic.NotFoundError):
        return ProviderError("Anthropic does not know this model or endpoint.", code="model_not_found")
    if isinstance(exc, anthropic.RateLimitError):
        return ProviderError("Anthropic rate limit reached.", code="rate_limited", retryable=True)
    if isinstance(exc, anthropic.BadRequestError):
        return ProviderError(f"Anthropic rejected the request: {exc.message}", code="bad_request")
    if isinstance(exc, anthropic.APIStatusError):
        retryable = exc.status_code >= 500
        return ProviderError(
            f"Anthropic API error {exc.status_code}: {exc.message}", code="api_error", retryable=retryable
        )
    if isinstance(exc, anthropic.APITimeoutError):
        return ProviderError("The Anthropic request timed out.", code="timeout", retryable=True)
    if isinstance(exc, anthropic.APIConnectionError):
        return ProviderError("Could not reach the Anthropic API.", code="connection", retryable=True)
    return ProviderError(f"Unexpected Anthropic error: {type(exc).__name__}", code="unknown")


class AnthropicChat(ChatSession):
    def __init__(self, client: anthropic.AsyncAnthropic, config: ChatConfig, use_fallback: bool) -> None:
        super().__init__(config)
        self._client = client
        self._use_fallback = use_fallback
        self._messages: list[dict[str, Any]] = []
        self._tools = [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema}
            for t in config.tools
        ]

    def add_user_text(self, text: str) -> None:
        self._messages.append({"role": "user", "content": text})

    def add_tool_results(self, results: list[ToolResult]) -> None:
        # All results of one assistant turn go back in a single user message.
        self._messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": r.call_id,
                        "content": r.content,
                        "is_error": r.is_error,
                    }
                    for r in results
                ],
            }
        )

    async def complete(self) -> LLMTurn:
        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "max_tokens": self.config.max_tokens,
            "system": self.config.system,
            "messages": self._messages,
            "thinking": {"type": "adaptive"},
            "cache_control": {"type": "ephemeral"},
        }
        if self.config.effort:
            kwargs["output_config"] = {"effort": self.config.effort}
        if self._tools:
            kwargs["tools"] = self._tools
        try:
            if self._use_fallback:
                # A safety decline is re-run server-side on a fallback model in the same call.
                response = await self._client.beta.messages.create(
                    betas=[FALLBACK_BETA], fallbacks="default", **kwargs
                )
            else:
                response = await self._client.messages.create(**kwargs)
        except anthropic.APIError as exc:
            raise _map_error(exc) from exc

        # Replay the full content (thinking blocks included) unchanged on the next turn.
        self._messages.append({"role": "assistant", "content": response.content})

        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                args = block.input if isinstance(block.input, dict) else {}
                calls.append(ToolCall(id=block.id, name=block.name, arguments=args))

        u = response.usage
        usage = Usage(
            input_tokens=u.input_tokens or 0,
            output_tokens=u.output_tokens or 0,
            cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
            cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
        )
        detail = None
        if response.stop_reason == "refusal":
            stop = "refusal"
            sd = getattr(response, "stop_details", None)
            if sd is not None:
                detail = getattr(sd, "explanation", None) or getattr(sd, "category", None)
        elif response.stop_reason == "tool_use" and calls:
            stop = "tool_use"
        elif response.stop_reason == "max_tokens":
            stop = "max_tokens"
        else:
            stop = "end"
        return LLMTurn(
            text="\n".join(text_parts).strip(),
            tool_calls=calls,
            usage=usage,
            stop_reason=stop,
            model=response.model,
            detail=detail,
            request_id=getattr(response, "_request_id", None),
        )


class AnthropicProvider(LLMProvider):
    name = "anthropic"
    env_var = "ANTHROPIC_API_KEY"

    def __init__(self) -> None:
        self._client: anthropic.AsyncAnthropic | None = None

    def is_configured(self) -> bool:
        return get_settings().anthropic_api_key is not None

    def default_model(self) -> str:
        return get_settings().anthropic_default_model

    def _get_client(self) -> anthropic.AsyncAnthropic:
        self.ensure_configured()
        if self._client is None:
            s = get_settings()
            assert s.anthropic_api_key is not None
            self._client = anthropic.AsyncAnthropic(
                api_key=s.anthropic_api_key.get_secret_value(),
                timeout=s.llm_request_timeout_s,
                max_retries=2,
            )
        return self._client

    def start_chat(self, config: ChatConfig) -> ChatSession:
        s = get_settings()
        use_fallback = s.anthropic_refusal_fallback and config.model in ANTHROPIC_FALLBACK_MODELS
        return AnthropicChat(self._get_client(), config, use_fallback)

    async def list_models(self) -> list[str]:
        client = self._get_client()
        try:
            ids: list[str] = []
            async for m in client.models.list():
                ids.append(m.id)
                if len(ids) >= 100:
                    break
            return ids
        except anthropic.APIError as exc:
            raise _map_error(exc) from exc
