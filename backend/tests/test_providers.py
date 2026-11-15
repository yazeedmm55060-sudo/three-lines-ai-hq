"""Adapter-level tests for the two provider modules.

No network: a stub stands in for the SDK client so we can assert exactly what request
each adapter builds and how it reads a response. Whether a real key works is checked
from the running app (Settings -> Test connection), not here."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace as NS

import anthropic
import httpx2
import openai
import pytest

from app.providers.anthropic_provider import FALLBACK_BETA, AnthropicChat, _map_error
from app.providers.base import ChatConfig, ProviderNotConfigured, ToolResult, ToolSpec
from app.providers.openai_provider import OpenAIChat
from app.providers.openai_provider import _map_error as openai_map_error
from app.providers.registry import get_provider, reset_providers

TOOL = ToolSpec("lookup", "Look something up.", {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]})


class Recorder:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


def anthropic_response(content, stop_reason, **usage):
    u = NS(input_tokens=usage.get("input", 10), output_tokens=usage.get("output", 5),
           cache_read_input_tokens=usage.get("cache_read", 0), cache_creation_input_tokens=usage.get("cache_write", 0))
    return NS(content=content, stop_reason=stop_reason, usage=u, model="claude-opus-5-5", stop_details=None,
              _request_id="req_1")


def test_anthropic_request_shape_tool_loop_and_usage():
    thinking = NS(type="thinking", thinking="", signature="sig")
    first = anthropic_response([thinking, NS(type="text", text="Let me check."),
                                NS(type="tool_use", id="tu_1", name="lookup", input={"q": "x"})],
                               "tool_use", input=100, output=20, cache_read=50, cache_write=7)
    second = anthropic_response([NS(type="text", text="Answer.")], "end_turn")
    plain, beta = Recorder([]), Recorder([first, second])
    client = NS(messages=plain, beta=NS(messages=beta))
    chat = AnthropicChat(client, ChatConfig(model="claude-opus-5-5", system="SYS", tools=[TOOL],
                                            max_tokens=16000, effort="medium"), use_fallback=True)
    chat.add_user_text("hello")
    turn = asyncio.run(chat.complete())

    req = beta.calls[0]
    assert plain.calls == []  # the refusal-fallback request goes through the beta endpoint
    assert req["betas"] == [FALLBACK_BETA] and req["fallbacks"] == "default"
    assert req["model"] == "claude-opus-5-5" and req["max_tokens"] == 16000 and req["system"] == "SYS"
    assert req["thinking"] == {"type": "adaptive"} and req["output_config"] == {"effort": "medium"}
    assert req["cache_control"] == {"type": "ephemeral"}
    assert req["tools"] == [{"name": "lookup", "description": "Look something up.", "input_schema": TOOL.input_schema}]
    assert "temperature" not in req and "tool_choice" not in req and "budget_tokens" not in str(req)

    assert turn.stop_reason == "tool_use" and turn.text == "Let me check."
    assert turn.tool_calls[0].id == "tu_1" and turn.tool_calls[0].arguments == {"q": "x"}
    assert (turn.usage.input_tokens, turn.usage.output_tokens, turn.usage.cache_read_tokens,
            turn.usage.cache_write_tokens) == (100, 20, 50, 7)

    chat.add_tool_results([ToolResult("tu_1", "result text"), ToolResult("tu_2", "boom", is_error=True)])
    turn2 = asyncio.run(chat.complete())
    assert turn2.stop_reason == "end" and turn2.text == "Answer."
    messages = beta.calls[1]["messages"]
    assert [m["role"] for m in messages[:3]] == ["user", "assistant", "user"]
    assert messages[1]["content"][0] is thinking  # thinking block replayed untouched
    assert messages[2]["content"] == [
        {"type": "tool_result", "tool_use_id": "tu_1", "content": "result text", "is_error": False},
        {"type": "tool_result", "tool_use_id": "tu_2", "content": "boom", "is_error": True},
    ]


def test_anthropic_without_fallback_uses_plain_endpoint_and_reads_refusal():
    refusal = anthropic_response([], "refusal")
    refusal.stop_details = NS(category="cyber", explanation="Declined for safety.")
    plain = Recorder([refusal])
    chat = AnthropicChat(NS(messages=plain, beta=NS(messages=Recorder([]))),
                         ChatConfig(model="claude-haiku-5-5", system="S"), use_fallback=False)
    chat.add_user_text("x")
    turn = asyncio.run(chat.complete())
    assert "betas" not in plain.calls[0] and "fallbacks" not in plain.calls[0] and "tools" not in plain.calls[0]
    assert turn.stop_reason == "refusal" and turn.detail == "Declined for safety."


def _status_error(cls, status):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx2.Response(status, request=request), body=None)


def test_anthropic_error_mapping_separates_retryable_from_fatal():
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    cases = [
        (_status_error(anthropic.AuthenticationError, 401), "auth", False),
        (_status_error(anthropic.NotFoundError, 404), "model_not_found", False),
        (_status_error(anthropic.BadRequestError, 400), "bad_request", False),
        (_status_error(anthropic.RateLimitError, 429), "rate_limited", True),
        (_status_error(anthropic.InternalServerError, 500), "api_error", True),
        (anthropic.APITimeoutError(request=request), "timeout", True),
        (anthropic.APIConnectionError(request=request), "connection", True),
    ]
    for exc, code, retryable in cases:
        mapped = _map_error(exc)
        assert (mapped.code, mapped.retryable) == (code, retryable), type(exc).__name__


def openai_response(content=None, tool_calls=None, finish="stop", refusal=None):
    msg = NS(content=content, tool_calls=tool_calls, refusal=refusal)
    usage = NS(prompt_tokens=120, completion_tokens=30, prompt_tokens_details=NS(cached_tokens=20))
    return NS(choices=[NS(message=msg, finish_reason=finish)], usage=usage, model="gpt-test", _request_id="r")


def test_openai_request_shape_tool_loop_and_bad_json():
    tc_good = NS(id="c1", function=NS(name="lookup", arguments='{"q": "x"}'))
    tc_bad = NS(id="c2", function=NS(name="lookup", arguments="{not json"))
    rec = Recorder([openai_response(tool_calls=[tc_good, tc_bad], finish="tool_calls"),
                    openai_response(content="Done.")])
    chat = OpenAIChat(NS(chat=NS(completions=rec)), ChatConfig(model="gpt-test", system="SYS", tools=[TOOL], max_tokens=4000))
    chat.add_user_text("hello")
    turn = asyncio.run(chat.complete())
    req = rec.calls[0]
    assert req["model"] == "gpt-test" and req["max_completion_tokens"] == 4000
    assert req["messages"][0] == {"role": "system", "content": "SYS"}
    assert req["tools"] == [{"type": "function", "function": {"name": "lookup", "description": "Look something up.",
                                                              "parameters": TOOL.input_schema}}]
    assert turn.stop_reason == "tool_use"
    assert turn.tool_calls[0].arguments == {"q": "x"} and turn.tool_calls[0].parse_error is None
    assert turn.tool_calls[1].parse_error  # unparseable arguments are flagged, never guessed
    assert (turn.usage.input_tokens, turn.usage.cache_read_tokens, turn.usage.output_tokens) == (100, 20, 30)

    chat.add_tool_results([ToolResult("c1", "ok"), ToolResult("c2", "bad args", is_error=True)])
    turn2 = asyncio.run(chat.complete())
    assert turn2.stop_reason == "end" and turn2.text == "Done."
    sent = rec.calls[1]["messages"]
    assert sent[2]["role"] == "assistant" and [t["id"] for t in sent[2]["tool_calls"]] == ["c1", "c2"]
    assert sent[3] == {"role": "tool", "tool_call_id": "c1", "content": "ok"}
    assert sent[4] == {"role": "tool", "tool_call_id": "c2", "content": "ERROR: bad args"}


def test_openai_refusal_and_length():
    rec = Recorder([openai_response(refusal="I can't help with that."), openai_response(content="cut", finish="length")])
    chat = OpenAIChat(NS(chat=NS(completions=rec)), ChatConfig(model="m", system="S"))
    chat.add_user_text("x")
    assert asyncio.run(chat.complete()).stop_reason == "refusal"
    assert asyncio.run(chat.complete()).stop_reason == "max_tokens"


def test_openai_error_mapping():
    import httpx

    request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    try:
        rate = openai.RateLimitError("slow down", response=httpx.Response(429, request=request), body=None)
        auth = openai.AuthenticationError("no", response=httpx.Response(401, request=request), body=None)
    except TypeError:
        pytest.skip("openai SDK error constructors changed")
    assert (openai_map_error(rate).code, openai_map_error(rate).retryable) == ("rate_limited", True)
    assert (openai_map_error(auth).code, openai_map_error(auth).retryable) == ("auth", False)


def test_unconfigured_providers_raise_instead_of_answering():
    from app.config import get_settings

    get_settings.cache_clear()
    reset_providers()
    for name, env in (("anthropic", "ANTHROPIC_API_KEY"), ("openai", "OPENAI_API_KEY")):
        provider = get_provider(name)
        assert provider.is_configured() is False
        with pytest.raises(ProviderNotConfigured, match=env):
            provider.start_chat(ChatConfig(model="m", system="s"))
        with pytest.raises(ProviderNotConfigured):
            asyncio.run(provider.list_models())


def test_openai_compatible_endpoint_is_used_and_named(monkeypatch):
    """OPENAI_BASE_URL points the OpenAI adapter at a compatible service such as Groq."""
    import httpx

    from app.config import get_settings

    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.groq.com/openai/v1")
    get_settings.cache_clear()
    reset_providers()
    try:
        client = get_provider("openai").get_client()
        assert str(client.base_url).rstrip("/") == "https://api.groq.com/openai/v1"
        request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        try:
            rate = openai.RateLimitError("slow down", response=httpx.Response(429, request=request), body=None)
        except TypeError:
            pytest.skip("openai SDK error constructors changed")
        err = openai_map_error(rate)
        assert err.retryable and "api.groq.com" in str(err) and "OpenAI" not in str(err)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
        reset_providers()
    assert get_settings().openai_base_url == ""


def test_tool_use_failed_is_returned_to_the_model_then_gives_up():
    """Groq answers 400 tool_use_failed for schema-invalid tool calls; the model gets the error and a retry."""
    import httpx

    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")

    def rejected():
        try:
            return openai.BadRequestError(
                "tool call validation failed: missing properties: 'key'",
                response=httpx.Response(400, request=request),
                body={"message": "tool call validation failed", "code": "tool_use_failed"},
            )
        except TypeError:
            pytest.skip("openai SDK error constructors changed")

    class Flaky:
        def __init__(self, outcomes):
            self.outcomes = list(outcomes)
            self.calls = []

        async def create(self, **kwargs):
            self.calls.append([dict(m) for m in kwargs["messages"]])
            item = self.outcomes.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

    ok = openai_response(content="Fixed.")
    flaky = Flaky([rejected(), ok])
    chat = OpenAIChat(NS(chat=NS(completions=flaky)), ChatConfig(model="m", system="SYS", tools=[TOOL]))
    chat.add_user_text("plan it")
    turn = asyncio.run(chat.complete())
    assert turn.text == "Fixed." and len(flaky.calls) == 2
    correction = flaky.calls[1][-1]
    assert correction["role"] == "user" and "did not match" in correction["content"] and "'key'" in correction["content"]

    always = Flaky([rejected(), rejected(), rejected()])
    chat = OpenAIChat(NS(chat=NS(completions=always)), ChatConfig(model="m", system="SYS", tools=[TOOL]))
    chat.add_user_text("plan it")
    with pytest.raises(Exception) as info:
        asyncio.run(chat.complete())
    assert getattr(info.value, "code", None) == "bad_request" and len(always.calls) == 3


def test_lenient_schema_moves_enum_and_required_into_descriptions():
    from app.agents.schemas import Basis  # noqa: F401  (the real report schema uses Literal enums)
    from app.providers.openai_provider import lenient_schema

    schema = {
        "type": "object",
        "required": ["basis", "required"],
        "properties": {
            "basis": {"type": "string", "enum": ["verified_document", "system_data", "assumption"], "description": "Evidence."},
            "required": {"type": "boolean"},  # a field that happens to be called "required" is kept
            "items": {"type": "array", "items": {"$ref": "#/$defs/F"}},
        },
        "$defs": {"F": {"type": "object", "required": ["x"], "properties": {"x": {"type": "string"}}}},
    }
    out = lenient_schema(schema)
    assert "required" not in out and "enum" not in out["properties"]["basis"]
    assert set(out["properties"]) == {"basis", "required", "items"}
    assert '"system_data"' in out["properties"]["basis"]["description"]
    assert out["properties"]["basis"]["description"].startswith("Evidence.")
    assert "Required fields: basis, required." in out["description"]
    assert "required" not in out["$defs"]["F"] and "Required fields: x." in out["$defs"]["F"]["description"]
    assert schema["properties"]["basis"]["enum"]  # the original is not modified

    plain = OpenAIChat(NS(), ChatConfig(model="m", system="s", tools=[TOOL]))
    loose = OpenAIChat(NS(), ChatConfig(model="m", system="s", tools=[TOOL]), lenient=True)
    assert plain._tools[0]["function"]["parameters"] == TOOL.input_schema
    assert "required" not in loose._tools[0]["function"]["parameters"]


# --------------------------------------------------------------------------- per-minute limits (Groq free tier)
class FailingThen:
    """Raises the given errors in turn, then answers."""

    def __init__(self, errors, response):
        self.errors = list(errors)
        self.response = response
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": [dict(m) for m in kwargs["messages"]]})
        if self.errors:
            raise self.errors.pop(0)
        return self.response


def _groq_error(cls, status, message, headers=None):
    import httpx

    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return cls(message, response=httpx.Response(status, headers=headers or {}, request=request), body=None)


TOO_LARGE = ("Error code: 413 - Request too large for model `openai/gpt-oss-120b` in organization `org_secret123` "
             "service tier `on_demand` on tokens per minute (TPM): Limit 8000, Requested {n}, please reduce your "
             "message size and try again. Need more tokens? Upgrade to Dev Tier today at https://console.groq.com/settings/billing")


def test_request_over_the_token_cap_is_shrunk_and_resent():
    err = _groq_error(openai.APIStatusError, 413, TOO_LARGE.format(n=8659))
    rec = FailingThen([err], openai_response(content="ok"))
    chat = OpenAIChat(NS(chat=NS(completions=rec)), ChatConfig(model="m", system="S", max_tokens=4096))
    chat.add_user_text("x")
    turn = asyncio.run(chat.complete())
    assert turn.text == "ok" and len(rec.calls) == 2
    assert rec.calls[1]["max_completion_tokens"] == 4096 - 659 - 300  # the excess plus a margin


def test_long_tool_results_are_trimmed_when_the_output_limit_is_not_enough():
    err = _groq_error(openai.APIStatusError, 413, TOO_LARGE.format(n=12000))
    rec = FailingThen([err], openai_response(content="ok"))
    chat = OpenAIChat(NS(chat=NS(completions=rec)), ChatConfig(model="m", system="S", max_tokens=2048))
    chat.add_user_text("x")
    chat._messages.append({"role": "assistant", "content": None, "tool_calls": []})
    chat.add_tool_results([ToolResult("c1", "y" * 20000)])
    asyncio.run(chat.complete())
    sent = rec.calls[1]
    assert sent["max_completion_tokens"] == 1024
    tool = next(m for m in sent["messages"] if m["role"] == "tool")
    assert len(tool["content"]) < 20000 and "shortened to fit" in tool["content"]


def test_token_cap_error_names_the_limit_without_account_details():
    err = _groq_error(openai.APIStatusError, 413, TOO_LARGE.format(n=8659))
    mapped = openai_map_error(err)
    assert mapped.code == "token_limit" and "8659" in str(mapped) and "8000" in str(mapped)
    assert "org_secret123" not in str(mapped) and "billing" not in str(mapped)


def test_short_rate_limit_is_waited_out_inside_the_call(monkeypatch):
    from app.providers import openai_provider

    waits: list[float] = []

    async def no_sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(openai_provider.asyncio, "sleep", no_sleep)
    err = _groq_error(openai.RateLimitError, 429, "Rate limit reached on tokens per minute (TPM): Limit 8000, "
                                                   "Used 7000, Requested 3000. Please try again in 7.5s.")
    rec = FailingThen([err], openai_response(content="ok"))
    chat = OpenAIChat(NS(chat=NS(completions=rec)), ChatConfig(model="m", system="S"))
    chat.add_user_text("x")
    assert asyncio.run(chat.complete()).text == "ok"
    assert waits == [8.0]


def test_daily_quota_is_not_waited_for():
    from app.providers.openai_provider import rate_limit_wait

    daily = _groq_error(openai.RateLimitError, 429, "Rate limit reached on tokens per day (TPD): Limit 200000, "
                                                     "Used 199000, Requested 3000. Please try again in 7.5s.")
    long = _groq_error(openai.RateLimitError, 429, "Please try again in 4m2s.")
    assert rate_limit_wait(daily) is None and rate_limit_wait(long) is None


def test_invented_tool_name_gets_the_real_tool_list():
    err = _groq_error(openai.BadRequestError, 400, "Tool call validation failed: attempted to call tool 'json' "
                                                     "which was not in request.tools")
    err.code = "tool_use_failed"
    rec = FailingThen([err], openai_response(content="ok"))
    chat = OpenAIChat(NS(chat=NS(completions=rec)), ChatConfig(model="m", system="S", tools=[TOOL]))
    chat.add_user_text("x")
    asyncio.run(chat.complete())
    note = rec.calls[1]["messages"][-1]["content"]
    assert "does not exist" in note and "lookup" in note
