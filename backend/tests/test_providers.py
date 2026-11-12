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
