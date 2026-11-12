"""Embedding providers. `local` runs a real multilingual ONNX model on this machine
(no API key, nothing leaves the computer); `openai` calls the OpenAI embeddings API."""
from __future__ import annotations

import asyncio
import logging
import math
import multiprocessing
from abc import ABC, abstractmethod
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

from ..config import ROOT_DIR, get_settings
from ..providers.base import ProviderError
from ..providers.registry import get_provider

log = logging.getLogger("aihq.embeddings")

LOCAL_DIMS = {"sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2": 384}
INDEXED_DIMS = (384, 1536)  # dimensions with an ANN index in PostgreSQL


def _normalise(vec) -> list[float]:
    values = [float(x) for x in vec]
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


class Embedder(ABC):
    model_id: str

    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class LocalEmbedder(Embedder):
    """Runs the ONNX model in a child process.

    The model libraries plus the model take about 1 GB of RAM. Keeping them out of the
    backend process means that memory is only used while documents are being processed
    or searched: the worker starts on first use and exits after `idle_s` seconds without
    work (0 keeps it running)."""

    def __init__(self, model_name: str, idle_s: int = 600) -> None:
        self.model_name = model_name
        self.model_id = f"local:{model_name}"
        self.idle_s = idle_s
        self._cache = ROOT_DIR / "data" / "models"
        self._executor: ProcessPoolExecutor | None = None
        self._idle: asyncio.TimerHandle | None = None
        self._in_flight = 0

    @property
    def running(self) -> bool:
        return self._executor is not None

    def _get_executor(self) -> ProcessPoolExecutor:
        if self._executor is None:
            self._cache.mkdir(parents=True, exist_ok=True)
            self._executor = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
        return self._executor

    def close(self) -> None:
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None

    def _schedule_idle_close(self) -> None:
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        if self.idle_s > 0 and self._in_flight == 0:
            self._idle = asyncio.get_running_loop().call_later(self.idle_s, self._close_if_idle)

    def _close_if_idle(self) -> None:
        self._idle = None
        if self._in_flight == 0:
            log.info("embedding worker idle for %ss; stopping it to free memory", self.idle_s)
            self.close()

    async def embed(self, texts: list[str]) -> list[list[float]]:
        from .embed_worker import embed_in_worker

        if not texts:
            return []
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        self._in_flight += 1
        loop = asyncio.get_running_loop()
        try:
            for attempt in (1, 2):
                try:
                    return await loop.run_in_executor(
                        self._get_executor(), embed_in_worker, self.model_name, str(self._cache), texts
                    )
                except BrokenProcessPool:
                    self.close()  # the worker died (e.g. out of memory); start a fresh one once
                    if attempt == 2:
                        raise ProviderError(
                            "The local embedding worker stopped unexpectedly.", code="embedding_worker"
                        ) from None
            raise AssertionError("unreachable")
        finally:
            self._in_flight -= 1
            self._schedule_idle_close()


class OpenAIEmbedder(Embedder):
    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self.model_id = f"openai:{model_name}"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        import openai

        from ..providers.openai_provider import OpenAIProvider, _map_error

        provider = get_provider("openai")
        assert isinstance(provider, OpenAIProvider)
        client = provider.get_client()
        out: list[list[float]] = []
        try:
            for i in range(0, len(texts), 64):
                response = await client.embeddings.create(model=self.model_name, input=texts[i : i + 64])
                out.extend(_normalise(d.embedding) for d in sorted(response.data, key=lambda d: d.index))
        except openai.APIError as exc:
            raise _map_error(exc) from exc
        return out


_embedder: Embedder | None = None


def get_embedder() -> Embedder:
    global _embedder
    if _embedder is None:
        s = get_settings()
        if s.embedding_provider == "openai":
            _embedder = OpenAIEmbedder(s.openai_embedding_model)
        else:
            _embedder = LocalEmbedder(s.local_embedding_model, s.local_embedding_idle_s)
    return _embedder


def set_embedder(embedder: Embedder | None) -> None:
    global _embedder
    close_embedder()
    _embedder = embedder


def close_embedder() -> None:
    if isinstance(_embedder, LocalEmbedder):
        _embedder.close()
