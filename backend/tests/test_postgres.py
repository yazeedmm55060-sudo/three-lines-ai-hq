"""Checks that only make sense on real PostgreSQL + pgvector.

Skipped unless AIHQ_TEST_PG_URL points at a *_test database (see conftest). The client
fixture rebuilds that database from the Alembic migrations, so this also proves the
migrations produce a working schema."""
from __future__ import annotations

import asyncio
import math
import os
import uuid

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("AIHQ_TEST_PG_URL"), reason="AIHQ_TEST_PG_URL not set")

EXPECTED_TABLES = {
    "users", "agents", "conversations", "messages", "workflows", "workflow_steps", "tasks", "agent_tool_calls",
    "documents", "document_chunks", "reports", "approvals", "audit_logs", "system_settings",
}


def run(coro):
    return asyncio.run(coro)


async def _conn():
    import asyncpg

    return await asyncpg.connect(os.environ["AIHQ_TEST_PG_URL"].replace("postgresql+asyncpg://", "postgresql://"))


def _unit(seed: int, dim: int = 384) -> list[float]:
    v = [math.sin(seed * 1.7 + i * 0.37) for i in range(dim)]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


def test_schema_extension_and_migration(client):
    async def check():
        c = await _conn()
        try:
            ext = await c.fetchval("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            tables = {r["tablename"] for r in await c.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
            rev = await c.fetchval("SELECT version_num FROM alembic_version")
            hnsw = {r["indexname"] for r in await c.fetch(
                "SELECT indexname FROM pg_indexes WHERE tablename = 'document_chunks' AND indexdef ILIKE '%hnsw%'")}
            fks = await c.fetchval(
                "SELECT count(*) FROM information_schema.table_constraints WHERE constraint_type = 'FOREIGN KEY' AND table_schema = 'public'")
            jsonb = await c.fetchval(
                "SELECT data_type FROM information_schema.columns WHERE table_name = 'workflows' AND column_name = 'plan'")
            ts = await c.fetchval(
                "SELECT data_type FROM information_schema.columns WHERE table_name = 'tasks' AND column_name = 'created_at'")
            return ext, tables, rev, hnsw, fks, jsonb, ts
        finally:
            await c.close()

    ext, tables, rev, hnsw, fks, jsonb, ts = run(check())
    assert ext, "pgvector extension missing"
    assert EXPECTED_TABLES <= tables, EXPECTED_TABLES - tables
    assert rev == "0001"
    assert hnsw == {"ix_chunks_embedding_hnsw_384", "ix_chunks_embedding_hnsw_1536"}
    assert fks == 19  # every ForeignKey in models.py
    assert jsonb == "jsonb" and ts == "timestamp with time zone"


def test_vector_search_uses_hnsw_and_ranks_correctly(client):
    """384-dim vectors (the local model's size) through the real search code path."""
    from app.db import get_sessionmaker
    from app.documents import embeddings
    from app.documents.search import semantic_search
    from app.models import Document, DocumentChunk

    class Fixed(embeddings.Embedder):
        model_id = "test:fixed-384"

        async def embed(self, texts):
            return [_unit(int(t.split()[-1])) for t in texts]

    doc_id = uuid.uuid4()

    async def scenario():
        async with get_sessionmaker()() as db:
            db.add(Document(id=doc_id, filename="vectors.txt", stored_name=f"{doc_id.hex}.txt", extension="txt",
                            size_bytes=1, sha256=uuid.uuid4().hex + uuid.uuid4().hex, status="ready", doc_type="other"))
            for i in range(60):
                db.add(DocumentChunk(document_id=doc_id, chunk_index=i, text=f"passage {i}", embedding=_unit(i),
                                     embedding_model="test:fixed-384", embedding_dim=384))
            await db.commit()
        embeddings.set_embedder(Fixed())
        try:
            async with get_sessionmaker()() as db:
                hits = await semantic_search(db, "query 17", top_k=3)
        finally:
            embeddings.set_embedder(None)
        c = await _conn()
        try:
            await c.execute("SET enable_seqscan = off")
            q = "[" + ",".join(f"{x:.6f}" for x in _unit(17)) + "]"
            plan = "\n".join(r[0] for r in await c.fetch(
                "EXPLAIN SELECT id FROM document_chunks WHERE embedding_dim = 384 "
                "ORDER BY (embedding::vector(384)) <=> CAST($1 AS vector(384)) LIMIT 3", q))
            stored = await c.fetchval("SELECT vector_dims(embedding) FROM document_chunks WHERE document_id = $1 LIMIT 1", doc_id)
        finally:
            await c.close()
        return hits, plan, stored

    hits, plan, stored = run(scenario())
    assert stored == 384
    assert hits[0]["text"] == "passage 17" and hits[0]["score"] > 0.999
    assert [h["score"] for h in hits] == sorted([h["score"] for h in hits], reverse=True)
    assert "ix_chunks_embedding_hnsw_384" in plan, plan


def test_deleting_a_document_cascades_to_chunks(client):
    from app.db import get_sessionmaker
    from app.models import Document

    async def scenario():
        async with get_sessionmaker()() as db:
            doc = (await db.execute(Document.__table__.select().where(Document.filename == "vectors.txt"))).first()
            assert doc is not None
            await db.execute(Document.__table__.delete().where(Document.id == doc.id))
            await db.commit()
        c = await _conn()
        try:
            return await c.fetchval("SELECT count(*) FROM document_chunks WHERE document_id = $1", doc.id)
        finally:
            await c.close()

    assert run(scenario()) == 0
