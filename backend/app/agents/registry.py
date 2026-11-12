"""Registry of the six agent modules."""
from __future__ import annotations

from . import ceo, documents, finance, hr, legal, operations
from .base import AgentDefinition

_DEFINITIONS: dict[str, AgentDefinition] = {
    m.DEFINITION.key: m.DEFINITION for m in (ceo, finance, hr, legal, documents, operations)
}
SPECIALISTS = tuple(k for k in _DEFINITIONS if k != "ceo")


def get_definition(key: str) -> AgentDefinition:
    try:
        return _DEFINITIONS[key]
    except KeyError:
        raise KeyError(f"Unknown agent '{key}'") from None


def all_definitions() -> list[AgentDefinition]:
    return list(_DEFINITIONS.values())
