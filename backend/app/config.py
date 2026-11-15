"""Application settings. Every secret comes from the environment / ai-hq/.env and is
held as SecretStr so it never appears in logs, reprs or API responses."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]  # ai-hq/
BACKEND_DIR = ROOT_DIR / "backend"

ANTHROPIC_MODELS = [
    "claude-opus-5-5",
    "claude-sonnet-5-5",
    "claude-haiku-5-5",
    "claude-fable-5-2",
]
# Models that accept the server-side refusal fallback parameter.
ANTHROPIC_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"}
EFFORT_LEVELS = ["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+asyncpg://aihq:change-me@127.0.0.1:5432/aihq"
    secret_key: SecretStr = SecretStr("")
    session_minutes: int = 720
    cors_origins: str = "http://localhost:3000"

    # --- AI providers -----------------------------------------------------
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    default_provider: Literal["anthropic", "openai"] = "anthropic"
    anthropic_default_model: str = "claude-opus-5-5"
    openai_default_model: str = "gpt-5"
    # Empty = api.openai.com. Any OpenAI-compatible Chat Completions endpoint works, e.g. Groq
    # (https://api.groq.com/openai/v1) or Google Gemini (https://generativelanguage.googleapis.com/v1beta/openai/).
    openai_base_url: str = ""
    anthropic_refusal_fallback: bool = True
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    llm_max_tokens: int = Field(16000, ge=1024, le=64000)
    llm_request_timeout_s: float = Field(180.0, gt=5)

    # --- Orchestration guard rails ----------------------------------------
    max_agent_depth: int = Field(2, ge=1, le=4)
    max_agent_calls: int = Field(12, ge=1, le=40)
    max_subtasks: int = Field(6, ge=1, le=12)
    max_tool_rounds: int = Field(8, ge=1, le=20)
    max_parallel_agents: int = Field(3, ge=1, le=6)
    max_retries: int = Field(2, ge=0, le=5)
    retry_backoff_s: float = Field(2.0, ge=0, le=30)
    agent_timeout_s: float = Field(240.0, gt=5)
    workflow_timeout_s: float = Field(900.0, gt=10)
    workflow_token_budget: int = Field(400_000, ge=10_000)

    # --- Documents ---------------------------------------------------------
    upload_dir: Path = ROOT_DIR / "data" / "uploads"
    max_upload_mb: int = Field(25, ge=1, le=200)
    embedding_provider: Literal["local", "openai"] = "local"
    local_embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    # The local model runs in a worker process that exits after this many idle seconds (0 = never).
    local_embedding_idle_s: int = Field(600, ge=0)
    openai_embedding_model: str = "text-embedding-3-small"
    chunk_chars: int = Field(900, ge=200, le=4000)
    chunk_overlap: int = Field(150, ge=0, le=1000)

    # --- Odoo --------------------------------------------------------------
    odoo_mode: Literal["mock", "live"] = "mock"
    odoo_url: str = ""
    odoo_db: str = ""
    odoo_username: str = ""
    odoo_api_key: SecretStr | None = None
    odoo_protocol: Literal["auto", "xmlrpc", "json2"] = "auto"
    odoo_allow_write: bool = False
    odoo_timeout_s: float = Field(20.0, gt=1)

    @field_validator("anthropic_api_key", "openai_api_key", "odoo_api_key", mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        if v is None:
            return None
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if len(s.secret_key.get_secret_value()) < 32:
        raise RuntimeError(
            "SECRET_KEY is missing or shorter than 32 characters. "
            "Run: python scripts/setup_env.py  (it writes ai-hq/.env)"
        )
    return s
