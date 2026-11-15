"""Semantic search over document chunks, returning passages with exact source references."""
from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Document, DocumentChunk
from .embeddings import INDEXED_DIMS, get_embedder


def _result(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "chunk_id": str(row["chunk_id"]),
        "document_id": str(row["document_id"]),
        "document_name": row["filename"],
        "doc_type": row["doc_type"],
        "chunk_index": row["chunk_index"],
        "page": row["page"],
        "section": row["section"],
        "score": round(float(row["score"]), 4),
        "text": row["text"],
    }


async def semantic_search(
    db: AsyncSession,
    query: str,
    *,
    top_k: int = 5,
    doc_type: str | None = None,
    document_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    query = query.strip()
    if not query:
        return []
    top_k = max(1, min(top_k, 20))
    embedder = get_embedder()
    vector = (await embedder.embed([query]))[0]
    dim = len(vector)

    if db.bind.dialect.name == "postgresql":
        literal = json.dumps(vector, separators=(",", ":"))
        # Casting to a fixed dimension lets PostgreSQL use the partial HNSW index.
        if dim in INDEXED_DIMS:
            col, q = f"(c.embedding::vector({dim}))", f"CAST(CAST(:q AS TEXT) AS vector({dim}))"
        else:
            col, q = "c.embedding", "CAST(CAST(:q AS TEXT) AS vector)"
        filters = ["c.embedding_model = :model", "c.embedding_dim = :dim", "d.status = 'ready'"]
        params: dict[str, Any] = {"q": literal, "model": embedder.model_id, "dim": dim, "k": top_k}
        if doc_type:
            filters.append("d.doc_type = :doc_type")
            params["doc_type"] = doc_type
        if document_id:
            filters.append("d.id = :document_id")
            params["document_id"] = document_id
        sql = text(
            f"SELECT c.id AS chunk_id, c.document_id, c.chunk_index, c.page, c.section, c.text, "
            f"d.filename, d.doc_type, 1 - ({col} <=> {q}) AS score "
            f"FROM document_chunks c JOIN documents d ON d.id = c.document_id "
            f"WHERE {' AND '.join(filters)} ORDER BY {col} <=> {q} LIMIT :k"
        )
        rows = (await db.execute(sql, params)).mappings().all()
        return [_result(dict(r)) for r in rows]

    # SQLite (tests / no-Docker smoke run): exact cosine similarity in Python.
    stmt = (
        select(DocumentChunk, Document.filename, Document.doc_type)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            DocumentChunk.embedding_model == embedder.model_id,
            DocumentChunk.embedding_dim == dim,
            Document.status == "ready",
        )
    )
    if doc_type:
        stmt = stmt.where(Document.doc_type == doc_type)
    if document_id:
        stmt = stmt.where(Document.id == document_id)
    scored = []
    for chunk, filename, dtype in (await db.execute(stmt)).all():
        if not chunk.embedding:
            continue
        score = sum(a * b for a, b in zip(vector, chunk.embedding, strict=True))
        scored.append(
            _result(
                {
                    "chunk_id": chunk.id,
                    "document_id": chunk.document_id,
                    "filename": filename,
                    "doc_type": dtype,
                    "chunk_index": chunk.chunk_index,
                    "page": chunk.page,
                    "section": chunk.section,
                    "score": score,
                    "text": chunk.text,
                }
            )
        )
    scored.sort(key=lambda r: r["score"], reverse=True)
    return scored[:top_k]
