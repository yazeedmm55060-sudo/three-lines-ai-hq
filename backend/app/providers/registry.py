"""Provider registry. Tests swap providers in with `set_provider`."""
from __future__ import annotations

from ..config import get_settings
from .anthropic_provider import AnthropicProvider
from .base import LLMProvider, ProviderError
from .openai_provider import OpenAIProvider

_providers: dict[str, LLMProvider] = {}


def _ensure() -> None:
    if not _providers:
        _providers["anthropic"] = AnthropicProvider()
        _providers["openai"] = OpenAIProvider()


def get_provider(name: str | None = None) -> LLMProvider:
    _ensure()
    name = name or get_settings().default_provider
    try:
        return _providers[name]
    except KeyError:
        raise ProviderError(f"Unknown AI provider '{name}'.", code="unknown_provider") from None


def provider_names() -> list[str]:
    _ensure()
    return sorted(_providers)


def set_provider(name: str, provider: LLMProvider) -> None:
    _ensure()
    _providers[name] = provider


def reset_providers() -> None:
    _providers.clear()


def any_provider_configured() -> bool:
    _ensure()
    return any(p.is_configured() for p in _providers.values())
