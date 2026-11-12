"""THREE LINES AI HQ - backend entry point.

Run:  uvicorn app.main:app --host 127.0.0.1 --port 8000   (from ai-hq/backend)
Docs: http://localhost:8000/docs
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, text

from .agents.registry import all_definitions
from .api import admin, agents, approvals, auth, business, conversations, documents, workflows, ws
from .config import get_settings
from .db import Base, dispose_engine, get_engine, get_sessionmaker
from .documents.embeddings import close_embedder
from .models import Agent, SystemSetting
from .odoo import service as odoo_service
from .orchestration.manager import manager, recover_interrupted
from .security import origin_allowed

log = logging.getLogger("aihq")


async def seed_agents() -> None:
    """Make sure every agent module has its configuration row."""
    async with get_sessionmaker()() as db:
        existing = {a.key: a for a in (await db.execute(select(Agent))).scalars().all()}
        for d in all_definitions():
            row = existing.get(d.key)
            if row is None:
                db.add(Agent(key=d.key, name=d.name, title=d.title, description=d.description))
            else:
                row.name, row.title, row.description = d.name, d.title, d.description
        await db.commit()


async def load_runtime_settings() -> None:
    async with get_sessionmaker()() as db:
        row = await db.get(SystemSetting, "odoo_mode")
        if row and row.value and row.value.get("mode") in ("mock", "live"):
            odoo_service.set_mode(row.value["mode"])


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # The SDK loggers can print request details at DEBUG; keep them quiet.
    for noisy in ("httpx", "httpx2", "httpcore", "anthropic", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    engine = get_engine()
    if settings.is_sqlite:
        # Development/test fallback only. PostgreSQL schemas are managed by Alembic.
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    await seed_agents()
    await load_runtime_settings()
    interrupted = await recover_interrupted()
    if interrupted:
        log.warning("marked %d workflow(s) interrupted by the previous shutdown as failed", interrupted)
    yield
    await manager.shutdown()
    close_embedder()
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="THREE LINES AI HQ",
        version="0.1.0",
        description="Locally hosted multi-agent company operating system.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization"],
    )

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if not origin_allowed(request):
            return JSONResponse({"detail": "Request origin is not allowed."}, status_code=403)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError):
        # Readable field errors without echoing the submitted values (they may be secrets).
        problems = []
        for err in exc.errors()[:10]:
            loc = ".".join(str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path"))
            problems.append(f"{loc}: {err.get('msg')}" if loc else str(err.get("msg")))
        return JSONResponse({"detail": "; ".join(problems) or "Invalid request."}, status_code=422)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        log.exception("unhandled error")
        return JSONResponse({"detail": "Internal server error."}, status_code=500)

    @app.get("/api/health", tags=["system"])
    async def health():
        db_ok = True
        try:
            async with get_sessionmaker()() as db:
                await db.execute(text("SELECT 1"))
        except Exception:
            db_ok = False
        return JSONResponse(
            {"status": "ok" if db_ok else "degraded", "database": db_ok, "running_workflows": manager.running_count},
            status_code=200 if db_ok else 503,
        )

    for module in (auth, agents, conversations, workflows, documents, approvals, business, admin, ws):
        app.include_router(module.router)
    return app


app = create_app()
