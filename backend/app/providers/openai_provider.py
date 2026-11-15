"""OpenAI provider, built on the official `openai` SDK (Chat Completions + tools).

With OPENAI_BASE_URL set, the same code talks to any OpenAI-compatible endpoint (Groq, Gemini, ...);
error messages then name that service instead of OpenAI."""
from __future__ import annotations

import asyncio
import json
import re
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
# Free tiers of compatible services (Groq) cap tokens per minute, counting the input plus the requested
# output limit. A request over that cap fails with 413 "Limit N, Requested M"; it is shrunk to fit instead.
TOKEN_LIMIT_RETRIES = 3
MIN_OUTPUT_TOKENS = 1024
# A per-minute rate limit is waited out inside the call (the service says how long), instead of failing
# the whole agent run and starting it again from scratch, which spends the same tokens a second time.
RATE_LIMIT_WAITS = 3
MAX_RATE_LIMIT_WAIT_S = 45.0
_TRY_AGAIN_RE = re.compile(r"try again in (?:(\d+)m)?([\d.]+)(ms|s)")
_TOKEN_LIMIT_RE = re.compile(r"Limit (\d+), Requested (\d+)")
_ACCOUNT_RE = re.compile(r"\s*in organization `?[\w-]+`?|\s*service tier `?\w+`?|\s*Need more tokens\?.*$|\s*Visit https?://\S+.*$")


def clean_message(message: str) -> str:
    """Service error text without account identifiers or upsell links."""
    return _ACCOUNT_RE.sub("", str(message)).strip()


def rate_limit_wait(exc: Exception) -> float | None:
    """Seconds to wait before resending, for a rate limit that clears within a short wait."""
    if not isinstance(exc, openai.RateLimitError) or token_limit_excess(exc) is not None:
        return None
    text = str(exc.message).lower()
    if "per day" in text or "insufficient_quota" in text or "exceeded your current quota" in text:
        return None
    wait: float | None = None
    match = _TRY_AGAIN_RE.search(text)
    if match:
        minutes, amount, unit = match.groups()
        wait = (int(minutes) * 60 if minutes else 0) + float(amount) / (1000 if unit == "ms" else 1)
    else:
        header = exc.response.headers.get("retry-after") if exc.response is not None else None
        try:
            wait = float(header) if header else None
        except ValueError:
            wait = None
    if wait is None or wait > MAX_RATE_LIMIT_WAIT_S:
        return None
    return wait + 0.5


def token_limit_excess(exc: Exception) -> tuple[int, int] | None:
    """(limit, requested) when the service refused the request for exceeding a per-minute token cap."""
    if not isinstance(exc, openai.APIStatusError) or exc.status_code not in (413, 429):
        return None
    match = _TOKEN_LIMIT_RE.search(str(exc.message))
    if not match:
        return None
    limit, requested = int(match.group(1)), int(match.group(2))
    return (limit, requested) if requested > limit else None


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
    over = token_limit_excess(exc)
    if over is not None:
        return ProviderError(
            f"{name}: this request needs {over[1]} tokens but the plan allows {over[0]} per minute. "
            "Choose a model with a higher limit in System Settings, or upgrade the plan.",
            code="token_limit",
        )
    if isinstance(exc, openai.RateLimitError):
        return ProviderError(f"{name} rate limit or quota reached.", code="rate_limited", retryable=True)
    if isinstance(exc, openai.BadRequestError):
        return ProviderError(f"{name} rejected the request: {clean_message(exc.message)}", code="bad_request")
    if isinstance(exc, openai.APIStatusError):
        return ProviderError(
            f"{name} API error {exc.status_code}: {clean_message(exc.message)}",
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
        self._max_tokens = config.max_tokens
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

    def _tool_rejected_note(self, message: str) -> str:
        names = ", ".join(t["function"]["name"] for t in self._tools)
        if "not in request.tools" in message:
            # Some models invent a tool (often "json") instead of calling the finish tool.
            return (f"Your previous tool call was rejected: that tool does not exist ({message[:300]}).\n"
                    f"The only tools are: {names}. Call one of them by its exact name.")
        return ("Your previous tool call was rejected because its arguments did not match the "
                f"tool's JSON schema: {message[:1500]}\nCall the tool again with arguments "
                "that match the schema exactly, including every required field.")

    def _shrink(self, excess: int) -> bool:
        """Make the next request about `excess` tokens smaller. False when nothing is left to cut."""
        excess += 300  # margin: the service counts tokens slightly differently from any estimate
        cut = min(excess, max(self._max_tokens - MIN_OUTPUT_TOKENS, 0))
        self._max_tokens -= cut
        excess -= cut
        if excess <= 0:
            return True
        # Trim the longest tool results first; about 3 characters per token for JSON and Arabic.
        chars = excess * 3
        note = "\n…[shortened to fit the service's per-minute token limit]"
        tools = sorted((m for m in self._messages if m["role"] == "tool"), key=lambda m: -len(m["content"] or ""))
        for message in tools:
            content = message["content"] or ""
            if len(content) <= 600:
                break
            keep = max(len(content) - chars, 500)
            chars -= len(content) - keep
            message["content"] = content[:keep] + note
            if chars <= 0:
                return True
        return chars < excess * 3

    async def complete(self) -> LLMTurn:
        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": self._messages,
            "max_completion_tokens": self._max_tokens,
        }
        if self._tools:
            kwargs["tools"] = self._tools
        # Some compatible services (Groq) validate tool arguments against the schema themselves and answer
        # 400 "tool_use_failed" instead of returning the bad call. Like our own validation errors, the
        # message goes back to the model so it can correct the call, a limited number of times.
        # A request over a per-minute token cap is shrunk (output limit first, then old tool results) and resent.
        schema_retries = shrinks = waits = 0
        while True:
            try:
                response = await self._client.chat.completions.create(**kwargs)
                break
            except openai.APIStatusError as exc:
                wait = rate_limit_wait(exc)
                if wait is not None and waits < RATE_LIMIT_WAITS:
                    waits += 1
                    await asyncio.sleep(wait)
                    continue
                over = token_limit_excess(exc)
                if over is not None and shrinks < TOKEN_LIMIT_RETRIES and self._shrink(over[1] - over[0]):
                    shrinks += 1
                    kwargs["max_completion_tokens"] = self._max_tokens
                    continue
                if (
                    over is None
                    and isinstance(exc, openai.BadRequestError)
                    and getattr(exc, "code", None) == "tool_use_failed"
                    and schema_retries < TOOL_USE_FAILED_RETRIES
                ):
                    schema_retries += 1
                    self._messages.append({"role": "user", "content": self._tool_rejected_note(str(exc.message))})
                    continue
                raise _map_error(exc) from exc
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
