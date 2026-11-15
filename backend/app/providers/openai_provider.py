"""OpenAI provider, built on the official `openai` SDK (Chat Completions + tools).

With OPENAI_BASE_URL set, the same code talks to any OpenAI-compatible endpoint (Groq, Gemini, ...);
error messages then name that service instead of OpenAI."""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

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


TOOL_USE_FAILED_RETRIES = 2


def lenient_schema(schema: Any) -> Any:
    """Copy of a JSON schema without `enum` and `required`, which are moved into descriptions.

    Compatible services such as Groq reject a schema-invalid tool call outright (400), so the agent never
    sees what was wrong. Sent this way, the call reaches our own pydantic validation, which is just as
    strict and returns the exact problem to the agent so it can correct itself."""
    if isinstance(schema, list):
        return [lenient_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key in ("enum", "required"):
            continue
        if key in ("properties", "$defs", "definitions") and isinstance(value, dict):
            # Maps of name -> schema: the names are field names (one may well be called "required").
            out[key] = {name: lenient_schema(sub) for name, sub in value.items()}
        else:
            out[key] = lenient_schema(value)
    notes = []
    if isinstance(schema.get("enum"), list):
        notes.append("Allowed values: " + ", ".join(json.dumps(v, ensure_ascii=False) for v in schema["enum"]) + ".")
    if isinstance(schema.get("required"), list) and schema["required"]:
        notes.append("Required fields: " + ", ".join(schema["required"]) + ".")
    if notes:
        out["description"] = " ".join(filter(None, [schema.get("description"), *notes]))
    return out


def service_label() -> str:
    """'OpenAI', or the host of the configured compatible endpoint (e.g. 'api.groq.com')."""
    base = get_settings().openai_base_url.strip()
    return (urlparse(base).hostname or base) if base else "OpenAI"


def _map_error(exc: Exception) -> ProviderError:
    name = service_label()
    if isinstance(exc, openai.AuthenticationError):
        return ProviderError(f"{name} rejected the API key.", code="auth")
    if isinstance(exc, openai.PermissionDeniedError):
        return ProviderError(f"The {name} API key lacks permission for this request.", code="permission")
    if isinstance(exc, openai.NotFoundError):
        return ProviderError(f"{name} does not know this model or endpoint.", code="model_not_found")
    if isinstance(exc, openai.RateLimitError):
        return ProviderError(f"{name} rate limit or quota reached.", code="rate_limited", retryable=True)
    if isinstance(exc, openai.BadRequestError):
        return ProviderError(f"{name} rejected the request: {exc.message}", code="bad_request")
    if isinstance(exc, openai.APIStatusError):
        return ProviderError(
            f"{name} API error {exc.status_code}: {exc.message}",
            code="api_error",
            retryable=exc.status_code >= 500,
        )
    if isinstance(exc, openai.APITimeoutError):
        return ProviderError(f"The {name} request timed out.", code="timeout", retryable=True)
    if isinstance(exc, openai.APIConnectionError):
        return ProviderError(f"Could not reach the {name} API.", code="connection", retryable=True)
    return ProviderError(f"Unexpected {name} error: {type(exc).__name__}", code="unknown")


class OpenAIChat(ChatSession):
    def __init__(self, client: openai.AsyncOpenAI, config: ChatConfig, *, lenient: bool = False) -> None:
        super().__init__(config)
        self._client = client
        self._messages: list[dict[str, Any]] = [{"role": "system", "content": config.system}]
        self._tools = [
            {
                "type": "function",
                "function": {"name": t.name, "description": t.description,
                             "parameters": lenient_schema(t.input_schema) if lenient else t.input_schema},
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
        # Some compatible services (Groq) validate tool arguments against the schema themselves and answer
        # 400 "tool_use_failed" instead of returning the bad call. Like our own validation errors, the
        # message goes back to the model so it can correct the call, a limited number of times.
        for attempt in range(TOOL_USE_FAILED_RETRIES + 1):
            try:
                response = await self._client.chat.completions.create(**kwargs)
                break
            except openai.BadRequestError as exc:
                if getattr(exc, "code", None) != "tool_use_failed" or attempt == TOOL_USE_FAILED_RETRIES:
                    raise _map_error(exc) from exc
                self._messages.append({
                    "role": "user",
                    "content": "Your previous tool call was rejected because its arguments did not match the "
                               f"tool's JSON schema: {str(exc.message)[:1500]}\nCall the tool again with arguments "
                               "that match the schema exactly, including every required field.",
                })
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
                base_url=s.openai_base_url.strip() or None,
                timeout=s.llm_request_timeout_s,
                max_retries=2,
            )
        return self._client

    def start_chat(self, config: ChatConfig) -> ChatSession:
        return OpenAIChat(self.get_client(), config, lenient=bool(get_settings().openai_base_url.strip()))

    async def list_models(self) -> list[str]:
        client = self.get_client()
        try:
            ids = [m.id async for m in client.models.list()]
        except openai.APIError as exc:
            raise _map_error(exc) from exc
        return sorted(ids)[:300]
