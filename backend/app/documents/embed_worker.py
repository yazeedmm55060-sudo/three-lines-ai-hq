"""Runs inside the embedding worker process. Kept free of application imports so the
child process starts quickly and the main backend never loads the model libraries."""
from __future__ import annotations

import math

_model: tuple[str, object] | None = None


def embed_in_worker(model_name: str, cache_dir: str, texts: list[str]) -> list[list[float]]:
    global _model
    if _model is None or _model[0] != model_name:
        from fastembed import TextEmbedding

        _model = (model_name, TextEmbedding(model_name=model_name, cache_dir=cache_dir))
    out = []
    for vec in _model[1].embed(texts, batch_size=16):  # type: ignore[attr-defined]
        values = [float(x) for x in vec]
        norm = math.sqrt(sum(v * v for v in values)) or 1.0
        out.append([v / norm for v in values])
    return out


def worker_pid() -> int:
    import os

    return os.getpid()
