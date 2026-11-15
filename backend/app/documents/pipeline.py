"""Document processing pipeline: extract -> classify -> metadata -> chunk -> embed."""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import delete

from ..config import get_settings
from ..db import get_sessionmaker
from ..events import bus
from ..models import Agent, Document, DocumentChunk
from ..providers import ProviderError
from ..providers.registry import get_provider
from .analyze import analyze_with_llm, basic_metadata, chunk_segments, classify_by_rules
from .embeddings import get_embedder
from .extract import ExtractionError, extract

log = logging.getLogger("aihq.documents")
_background: set[asyncio.Task] = set()


def schedule_processing(document_id: uuid.UUID) -> None:
    task = asyncio.create_task(process_document(document_id))
    _background.add(task)
    task.add_done_callback(_background.discard)


async def _set_status(document_id: uuid.UUID, status: str, **fields) -> None:
    async with get_sessionmaker()() as db:
        doc = await db.get(Document, document_id)
        if doc is None:
            return
        doc.status = status
        for k, v in fields.items():
            setattr(doc, k, v)
        await db.commit()
    bus.publish("document.status", document_id=str(document_id), status=status, error=fields.get("error"))


async def process_document(document_id: uuid.UUID) -> None:
    settings = get_settings()
    async with get_sessionmaker()() as db:
        doc = await db.get(Document, document_id)
        if doc is None:
            return
        path = settings.upload_dir / doc.stored_name
        ext = doc.extension
        agent = (await db.execute(Agent.__table__.select().where(Agent.key == "documents"))).mappings().first()
    await _set_status(document_id, "processing", error=None)
    try:
        extracted = await asyncio.to_thread(extract, path, ext)
        text = extracted.full_text
        meta = basic_metadata(text, extracted.info)

        doc_type, confidence = classify_by_rules(text)
        method = "rules"
        provider_name = agent["provider"] if agent else None
        model = agent["model"] if agent else None
        if get_provider(provider_name).is_configured():
            try:
                analysis, usage = await analyze_with_llm(text, provider_name, model, settings.llm_max_tokens)
                doc_type, confidence, method = analysis.doc_type, analysis.confidence, "llm"
                meta.update(
                    {
                        "title": analysis.title or meta["title"],
                        "summary": analysis.summary,
                        "parties": analysis.parties,
                        "key_dates": analysis.key_dates,
                        "key_amounts": analysis.key_amounts,
                        "llm_usage": usage,
                    }
                )
            except ProviderError as exc:
                meta["classification_note"] = f"Model analysis failed ({exc.code}); keyword rules used instead."
        else:
            meta["classification_note"] = "No AI provider configured; keyword rules used."

        chunks = chunk_segments(extracted.segments, settings.chunk_chars, settings.chunk_overlap)
        embedder = get_embedder()
        vectors: list[list[float]] = []
        for i in range(0, len(chunks), 32):
            vectors.extend(await embedder.embed([c.text for c in chunks[i : i + 32]]))

        async with get_sessionmaker()() as db:
            await db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
            for chunk, vector in zip(chunks, vectors, strict=True):  # a short embedding batch must fail, not drop passages
                db.add(
                    DocumentChunk(
                        document_id=document_id,
                        chunk_index=chunk.index,
                        page=chunk.page,
                        section=chunk.section,
                        text=chunk.text,
                        char_start=chunk.char_start,
                        char_end=chunk.char_end,
                        embedding=vector,
                        embedding_model=embedder.model_id,
                        embedding_dim=len(vector),
                    )
                )
            doc = await db.get(Document, document_id)
            if doc is None:
                return
            doc.status = "ready"
            doc.doc_type = doc_type
            doc.classification_method = method
            doc.classification_confidence = confidence
            doc.meta = meta
            doc.page_count = extracted.page_count
            doc.char_count = len(text)
            doc.chunk_count = len(chunks)
            doc.embedding_model = embedder.model_id
            doc.error = None
            doc.processed_at = datetime.now(timezone.utc)
            await db.commit()
        bus.publish("document.status", document_id=str(document_id), status="ready", doc_type=doc_type)
    except ExtractionError as exc:
        await _set_status(document_id, "failed", error=str(exc))
    except ProviderError as exc:
        await _set_status(document_id, "failed", error=f"Embedding failed: {exc}")
    except Exception as exc:  # keep the reason visible in the UI instead of a silent hang
        log.exception("document processing failed")
        await _set_status(document_id, "failed", error=f"Processing failed: {type(exc).__name__}: {exc}"[:500])
