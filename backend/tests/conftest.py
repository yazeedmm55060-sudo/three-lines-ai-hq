"""Test harness.

The suite runs against a throw-away SQLite file so it needs neither Docker nor an API
key. The ScriptedProvider below is a test double that lives only here: it lets the
orchestration logic (planning, delegation limits, retries, validation, cancellation) be
exercised deterministically. The application itself never fabricates model output."""
from __future__ import annotations

import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="aihq-tests-"))
os.environ.update(
    {
        "ENVIRONMENT": "test",
        "SECRET_KEY": "test-secret-key-test-secret-key-test-secret-key",
        "ANTHROPIC_API_KEY": "",
        "OPENAI_API_KEY": "",
        "OPENAI_BASE_URL": "",
        "OPENAI_DEFAULT_MODEL": "gpt-5",
        "DEFAULT_PROVIDER": "anthropic",
        "LLM_MAX_TOKENS": "16000",
        "MAX_PARALLEL_AGENTS": "3",
        "MAX_RETRIES": "2",
        "MAX_TOOL_ROUNDS": "8",
        "ODOO_MODE": "mock",
        "ODOO_ALLOW_WRITE": "false",
        "ODOO_URL": "",
        "ODOO_API_KEY": "",
        "EMBEDDING_PROVIDER": "local",
        "RETRY_BACKOFF_S": "0",
        "UPLOAD_DIR": str(_TMP / "uploads"),
        "CORS_ORIGINS": "http://localhost:3000",
    }
)

from app.providers.base import (  # noqa: E402
    ChatConfig,
    ChatSession,
    LLMProvider,
    LLMTurn,
    ToolCall,
    ToolResult,
    Usage,
)

ADMIN = {"username": "admin", "full_name": "Test Admin", "password": "Test-Passw0rd-2026"}


class ScriptedChat(ChatSession):
    def __init__(self, config: ChatConfig, handler: Callable[["ScriptedChat"], LLMTurn]) -> None:
        super().__init__(config)
        self.handler = handler
        self.user_texts: list[str] = []
        self.tool_results: list[list[ToolResult]] = []
        self.turns = 0

    @property
    def tool_names(self) -> set[str]:
        return {t.name for t in self.config.tools}

    def add_user_text(self, text: str) -> None:
        self.user_texts.append(text)

    def add_tool_results(self, results: list[ToolResult]) -> None:
        self.tool_results.append(results)

    async def complete(self) -> LLMTurn:
        self.turns += 1
        result = self.handler(self)
        if hasattr(result, "__await__"):
            result = await result
        return result


class ScriptedProvider(LLMProvider):
    name = "anthropic"
    env_var = "ANTHROPIC_API_KEY"

    def __init__(self, handler: Callable[[ScriptedChat], LLMTurn]) -> None:
        self.handler = handler
        self.sessions: list[ScriptedChat] = []

    def is_configured(self) -> bool:
        return True

    def default_model(self) -> str:
        return "scripted-test-model"

    def start_chat(self, config: ChatConfig) -> ChatSession:
        chat = ScriptedChat(config, self.handler)
        self.sessions.append(chat)
        return chat

    async def list_models(self) -> list[str]:
        return ["scripted-test-model"]


def call(name: str, arguments: dict, call_id: str | None = None) -> LLMTurn:
    return LLMTurn(
        text="",
        tool_calls=[ToolCall(id=call_id or f"call_{name}_{time.monotonic_ns()}", name=name, arguments=arguments)],
        usage=Usage(input_tokens=100, output_tokens=20),
        stop_reason="tool_use",
        model="scripted-test-model",
    )


def say(text: str) -> LLMTurn:
    return LLMTurn(text=text, tool_calls=[], usage=Usage(input_tokens=80, output_tokens=40),
                   stop_reason="end", model="scripted-test-model")


def _reset_pg_test_database(url: str) -> None:
    """Drop and rebuild the schema of a *test* PostgreSQL database, then run the migrations.

    Opt-in: set AIHQ_TEST_PG_URL (e.g. postgresql+asyncpg://aihq:...@127.0.0.1:5432/aihq_test).
    Refuses any database whose name does not end in _test, so the real one is never touched."""
    import asyncio

    import asyncpg
    from alembic import command
    from alembic.config import Config
    from sqlalchemy.engine import make_url

    name = make_url(url).database or ""
    if not name.endswith("_test"):
        raise RuntimeError(f"AIHQ_TEST_PG_URL must point at a database ending in _test, not {name!r}")

    async def reset() -> None:
        conn = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://"))
        try:
            await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        finally:
            await conn.close()

    asyncio.run(reset())
    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    """A fresh app + database per test module, with the first admin already signed in."""
    from fastapi.testclient import TestClient

    pg_url = os.environ.get("AIHQ_TEST_PG_URL")
    if pg_url:
        # Real PostgreSQL + pgvector: a fresh schema per module, built by the Alembic migrations.
        _reset_pg_test_database(pg_url)
        os.environ["DATABASE_URL"] = pg_url
    else:
        db_file = tmp_path_factory.mktemp("db") / "test.sqlite3"
        os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    from app.config import get_settings
    from app.documents import embeddings
    from app.odoo import service as odoo_service
    from app.providers import registry

    get_settings.cache_clear()
    registry.reset_providers()
    odoo_service.set_mode(None)
    embeddings.set_embedder(None)
    from app.main import create_app

    with TestClient(create_app()) as c:
        r = c.post("/api/auth/setup", json=ADMIN)
        assert r.status_code == 201, r.text
        yield c
    registry.reset_providers()


@pytest.fixture
def scripted():
    """Install a scripted provider for one test; returns a setter for the handler."""
    from app.providers import registry

    holder: dict = {}

    def install(handler):
        provider = ScriptedProvider(handler)
        registry.set_provider("anthropic", provider)
        holder["provider"] = provider
        return provider

    yield install
    registry.reset_providers()


def wait_for_workflow(client, workflow_id: str, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        wf = client.get(f"/api/workflows/{workflow_id}").json()
        if wf["status"] not in ("pending", "running") and not wf["live"]:
            return wf
        time.sleep(0.05)
    raise AssertionError(f"workflow {workflow_id} did not finish in {timeout}s")


def start_request(client, text: str) -> str:
    conv = client.post("/api/conversations", json={"title": "New conversation"}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": text})
    assert r.status_code == 202, r.text
    return r.json()["workflow"]["id"]
