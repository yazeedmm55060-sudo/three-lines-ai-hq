"""Async SQLAlchemy engine, session factory and portable column types.

PostgreSQL (with pgvector) is the real database. SQLite is supported only so the test
suite and a quick local smoke run work without Docker; vectors are then stored as JSON
text and similarity is computed in Python."""
from __future__ import annotations

import json
from collections.abc import AsyncIterator

from sqlalchemy import JSON, Text, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import NullPool
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.sql import expression
from sqlalchemy.types import TypeDecorator, UserDefinedType

from .config import get_settings

JSONType = JSON().with_variant(JSONB(), "postgresql")


class _PGVector(UserDefinedType):
    """DDL-only type: renders the pgvector column type."""

    cache_ok = True

    def get_col_spec(self, **kw):
        return "vector"


class vec_in(expression.FunctionElement):
    """Bind side: the value travels as text and PostgreSQL casts it to `vector`."""

    inherit_cache = True
    name = "vec_in"
    type = Text()


class vec_out(expression.FunctionElement):
    """Result side: PostgreSQL casts `vector` to text; the driver needs no codec."""

    inherit_cache = True
    name = "vec_out"
    type = Text()


@compiles(vec_in, "postgresql")
def _pg_vec_in(element, compiler, **kw):
    return "CAST(CAST(%s AS TEXT) AS vector)" % compiler.process(element.clauses, **kw)


@compiles(vec_out, "postgresql")
def _pg_vec_out(element, compiler, **kw):
    return "CAST(%s AS TEXT)" % compiler.process(element.clauses, **kw)


@compiles(vec_in)
@compiles(vec_out)
def _default_vec(element, compiler, **kw):
    return compiler.process(element.clauses, **kw)


class EmbeddingType(TypeDecorator):
    """pgvector `vector` on PostgreSQL, JSON text elsewhere. Python side: list[float].

    The wire format is always the text form `[0.1,0.2,…]`, which is both valid JSON and
    valid pgvector input, so no driver-level vector codec is required."""

    impl = Text
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(_PGVector())
        return dialect.type_descriptor(Text())

    def bind_expression(self, bindvalue):
        return vec_in(bindvalue)

    def column_expression(self, col):
        # Typed as this decorator so process_result_value still runs on the result.
        expr = vec_out(col)
        expr.type = self
        return expr

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return json.dumps([float(x) for x in value], separators=(",", ":"))

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, str):
            return json.loads(value)
        return [float(x) for x in value]


class Base(DeclarativeBase):
    pass


_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine, _sessionmaker
    if _engine is None:
        settings = get_settings()
        kwargs: dict = {"pool_pre_ping": True}
        if settings.is_sqlite:
            kwargs = {"connect_args": {"timeout": 30}}
        elif settings.environment == "test":
            # asyncpg connections belong to the event loop that opened them. Tests drive the
            # app from several loops (extra TestClients, asyncio.run), so pooled connections
            # would be reused across loops. The server runs one loop and keeps the pool.
            kwargs = {"poolclass": NullPool}
        _engine = create_async_engine(settings.database_url, **kwargs)
        if settings.is_sqlite:

            @event.listens_for(_engine.sync_engine, "connect")
            def _sqlite_pragmas(dbapi_conn, _record):  # pragma: no cover - trivial
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA foreign_keys=ON")
                cur.execute("PRAGMA journal_mode=WAL")
                cur.close()

        _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    get_engine()
    assert _sessionmaker is not None
    return _sessionmaker


async def get_db() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None
