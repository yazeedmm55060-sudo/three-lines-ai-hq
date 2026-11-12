from __future__ import annotations

import hashlib
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import audit_user
from ..config import get_settings
from ..db import get_db
from ..documents.analyze import DOC_TYPES
from ..documents.embeddings import get_embedder
from ..documents.extract import ALLOWED_EXTENSIONS, MIME_TYPES, extension_of, safe_filename, sniff_ok
from ..documents.pipeline import schedule_processing
from ..documents.search import semantic_search
from ..models import Document, DocumentChunk, User
from ..providers import ProviderError
from ..security import client_ip, get_current_user, require_role
from .serializers import document_out

router = APIRouter(prefix="/api/documents", tags=["documents"])


class SearchBody(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    top_k: int = Field(default=6, ge=1, le=20)
    doc_type: str | None = Field(default=None, max_length=32)


@router.get("")
async def list_documents(doc_type: str | None = None, db: AsyncSession = Depends(get_db),
                         _: User = Depends(get_current_user)):
    stmt = select(Document).order_by(Document.created_at.desc()).limit(300)
    if doc_type:
        stmt = stmt.where(Document.doc_type == doc_type)
    docs = (await db.execute(stmt)).scalars().all()
    by_type = dict(
        (await db.execute(select(Document.doc_type, func.count()).where(Document.status == "ready").group_by(Document.doc_type))).all()
    )
    return {
        "documents": [document_out(d) for d in docs],
        "by_type": {k or "unclassified": v for k, v in by_type.items()},
        "doc_types": list(DOC_TYPES),
        "embedding_model": get_embedder().model_id,
        "limits": {"max_upload_mb": get_settings().max_upload_mb, "extensions": sorted(ALLOWED_EXTENSIONS)},
        "embedding_idle_s": get_settings().local_embedding_idle_s if get_settings().embedding_provider == "local" else None,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_document(request: Request, file: UploadFile = File(...), db: AsyncSession = Depends(get_db),
                          user: User = Depends(require_role("operator"))):
    settings = get_settings()
    filename = safe_filename(file.filename or "document")
    ext = extension_of(filename)
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, f"Unsupported file type. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}.")

    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}.{ext}"  # never the user's file name on disk
    path = settings.upload_dir / stored_name
    digest = hashlib.sha256()
    size = 0
    head = b""
    try:
        with path.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                if not head:
                    head = chunk[:16]
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise HTTPException(413, f"The file is larger than {settings.max_upload_mb} MB.")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise HTTPException(422, "The file is empty.")
        if not sniff_ok(ext, head):
            raise HTTPException(415, f"The file content is not a real .{ext} file.")
    except HTTPException:
        path.unlink(missing_ok=True)
        raise

    sha = digest.hexdigest()
    duplicate = (await db.execute(select(Document).where(Document.sha256 == sha))).scalars().first()
    if duplicate is not None:
        path.unlink(missing_ok=True)
        raise HTTPException(409, f"This exact file is already in the document centre as '{duplicate.filename}'.")

    doc = Document(uploaded_by=user.id, filename=filename, stored_name=stored_name, extension=ext,
                   mime_type=MIME_TYPES[ext], size_bytes=size, sha256=sha, status="uploaded")
    db.add(doc)
    await db.flush()
    audit_user(db, user, "document.uploaded", resource_type="document", resource_id=str(doc.id),
               detail={"filename": filename, "size": size}, ip=client_ip(request))
    await db.commit()
    schedule_processing(doc.id)
    return document_out(doc)


@router.post("/search")
async def search_documents(body: SearchBody, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    try:
        hits = await semantic_search(db, body.query, top_k=body.top_k, doc_type=body.doc_type)
    except ProviderError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"query": body.query, "embedding_model": get_embedder().model_id, "results": hits}


@router.get("/{document_id}")
async def get_document(document_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    doc = await db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found.")
    chunks = (
        (
            await db.execute(
                select(DocumentChunk.id, DocumentChunk.chunk_index, DocumentChunk.page, DocumentChunk.section,
                       DocumentChunk.text)
                .where(DocumentChunk.document_id == doc.id)
                .order_by(DocumentChunk.chunk_index)
                .limit(400)
            )
        )
        .mappings()
        .all()
    )
    return {
        **document_out(doc),
        "chunks": [
            {"id": str(c["id"]), "chunk_index": c["chunk_index"], "page": c["page"], "section": c["section"], "text": c["text"]}
            for c in chunks
        ],
    }


@router.post("/{document_id}/reprocess")
async def reprocess_document(document_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db),
                             user: User = Depends(require_role("operator"))):
    doc = await db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found.")
    if doc.status == "processing":
        raise HTTPException(409, "The document is already being processed.")
    if not (get_settings().upload_dir / doc.stored_name).exists():
        raise HTTPException(410, "The stored file is missing; upload it again.")
    audit_user(db, user, "document.reprocess", resource_type="document", resource_id=str(doc.id), ip=client_ip(request))
    await db.commit()
    schedule_processing(doc.id)
    return {"ok": True}


@router.delete("/{document_id}")
async def delete_document(document_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db),
                          user: User = Depends(require_role("operator"))):
    doc = await db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found.")
    stored = get_settings().upload_dir / doc.stored_name
    audit_user(db, user, "document.deleted", resource_type="document", resource_id=str(doc.id),
               detail={"filename": doc.filename}, ip=client_ip(request))
    await db.delete(doc)
    await db.commit()
    stored.unlink(missing_ok=True)
    return {"ok": True}
