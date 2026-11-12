"""OpenAI provider, built on the official `openai` SDK (Chat Completions + tools)."""
from __future__ import annotations

import json
from typing import Any

import openai

from ..config import get_settings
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


def _map_error(exc: Exception) -> ProviderError:
    if isinstance(exc, openai.AuthenticationError):
        return ProviderError("OpenAI rejected the API key.", code="auth")
    if isinstance(exc, openai.PermissionDeniedError):
        return ProviderError("The OpenAI API key lacks permission for this request.", code="permission")
    if isinstance(exc, openai.NotFoundError):
        return ProviderError("OpenAI does not know this model or endpoint.", code="model_not_found")
    if isinstance(exc, openai.RateLimitError):
        return ProviderError("OpenAI rate limit or quota reached.", code="rate_limited", retryable=True)
    if isinstance(exc, openai.BadRequestError):
        return ProviderError(f"OpenAI rejected the request: {exc.message}", code="bad_request")
    if isinstance(exc, openai.APIStatusError):
        return ProviderError(
            f"OpenAI API error {exc.status_code}: {exc.message}",
            code="api_error",
            retryable=exc.status_code >= 500,
        )
    if isinstance(exc, openai.APITimeoutError):
        return ProviderError("The OpenAI request timed out.", code="timeout", retryable=True)
    if isinstance(exc, openai.APIConnectionError):
        return ProviderError("Could not reach the OpenAI API.", code="connection", retryable=True)
    return ProviderError(f"Unexpected OpenAI error: {type(exc).__name__}", code="unknown")


class OpenAIChat(ChatSession):
    def __init__(self, client: openai.AsyncOpenAI, config: ChatConfig) -> None:
        super().__init__(config)
        self._client = client
        self._messages: list[dict[str, Any]] = [{"role": "system", "content": config.system}]
        self._tools = [
            {
                "type": "function",
                "function": {"name": t.name, "description": t.description, "parameters": t.input_schema},
            }
            for t in config.tools
        ]

    def add_user_text(self, text: str) -> None:
        self._messages.append({"role": "user", "content": text})

    def add_tool_results(self, results: list[ToolResult]) -> None:
        for r in results:
            content = r.content if not r.is_error else f"ERROR: {r.content}"
            self._messages.append({"role": "tool", "tool_call_id": r.call_id, "content": content})

    async def complete(self) -> LLMTurn:
        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": self._messages,
            "max_completion_tokens": self.config.max_tokens,
        }
        if self._tools:
            kwargs["tools"] = self._tools
        try:
            response = await self._client.chat.completions.create(**kwargs)
        except openai.APIError as exc:
            raise _map_error(exc) from exc

        choice = response.choices[0]
        msg = choice.message
        assistant: dict[str, Any] = {"role": "assistant", "content": msg.content}
        calls: list[ToolCall] = []
        if msg.tool_calls:
            assistant["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ]
            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                    if not isinstance(args, dict):
                        raise ValueError("arguments are not a JSON object")
                    calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=args))
                except ValueError as exc:
                    calls.append(
                        ToolCall(id=tc.id, name=tc.function.name, arguments={}, parse_error=str(exc))
                    )
        self._messages.append(assistant)

        usage = Usage()
        if response.usage is not None:
            cached = 0
            details = getattr(response.usage, "prompt_tokens_details", None)
            if details is not None:
                cached = getattr(details, "cached_tokens", 0) or 0
            usage = Usage(
                input_tokens=max((response.usage.prompt_tokens or 0) - cached, 0),
                output_tokens=response.usage.completion_tokens or 0,
                cache_read_tokens=cached,
            )
        detail = None
        refusal = getattr(msg, "refusal", None)
        if refusal or choice.finish_reason == "content_filter":
            stop = "refusal"
            detail = refusal or "content_filter"
        elif calls:
            stop = "tool_use"
        elif choice.finish_reason == "length":
            stop = "max_tokens"
        else:
            stop = "end"
        return LLMTurn(
            text=(msg.content or "").strip(),
            tool_calls=calls,
            usage=usage,
            stop_reason=stop,
            model=response.model,
            detail=detail,
            request_id=getattr(response, "_request_id", None),
        )


class OpenAIProvider(LLMProvider):
    name = "openai"
    env_var = "OPENAI_API_KEY"

    def __init__(self) -> None:
        self._client: openai.AsyncOpenAI | None = None

    def is_configured(self) -> bool:
        return get_settings().openai_api_key is not None

    def default_model(self) -> str:
        return get_settings().openai_default_model

    def get_client(self) -> openai.AsyncOpenAI:
        self.ensure_configured()
        if self._client is None:
            s = get_settings()
            assert s.openai_api_key is not None
            self._client = openai.AsyncOpenAI(
                api_key=s.openai_api_key.get_secret_value(),
                timeout=s.llm_request_timeout_s,
                max_retries=2,
            )
        return self._client

    def start_chat(self, config: ChatConfig) -> ChatSession:
        return OpenAIChat(self.get_client(), config)

    async def list_models(self) -> list[str]:
        client = self.get_client()
        try:
            ids = [m.id async for m in client.models.list()]
        except openai.APIError as exc:
            raise _map_error(exc) from exc
        return sorted(ids)[:300]
