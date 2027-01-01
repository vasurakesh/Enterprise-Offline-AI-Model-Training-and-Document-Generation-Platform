"""The AI service: embeddings and reranking over HTTP, so that the models are loaded once and not in every
web and background process.

MODEL_DIR holds an `embedding` and a `reranker` folder (see `catalog`).
"""

import asyncio
import contextlib
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .encoder import Embedder, Reranker

BATCH = 16
MAX_ITEMS = 256
MAX_CHARACTERS = 20_000


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=MAX_ITEMS)
    kind: Literal["query", "passage"]


class RerankRequest(BaseModel):
    pairs: list[tuple[str, str]] = Field(min_length=1, max_length=MAX_ITEMS)


async def _in_batches(state, items: list, size, run) -> list:
    """Runs batches of similar length. The lock is released between them, so that a question waits for
    one batch at most while a long document is being indexed."""
    order = sorted(range(len(items)), key=lambda index: size(items[index]))
    results = [None] * len(items)
    for start in range(0, len(order), BATCH):
        part = order[start : start + BATCH]
        async with state.lock:
            values = await asyncio.to_thread(run, [items[index] for index in part])
        for index, value in zip(part, values.tolist(), strict=True):
            results[index] = value
    return results


def _handler(schema, run):
    async def handle(request: Request):
        try:
            body = schema.model_validate_json(await request.body())
        except ValidationError as exc:
            return JSONResponse({"error": str(exc)[:500]}, status_code=400)
        return JSONResponse(await run(request.app.state, body))

    return handle


async def _embed(state, body: EmbedRequest):
    texts = [text[:MAX_CHARACTERS] for text in body.texts]
    vectors = await _in_batches(state, texts, len, lambda part: state.embedder.encode(part, body.kind))
    return {"model": state.embedder.name, "vectors": vectors}


async def _rerank(state, body: RerankRequest):
    pairs = [(question[:MAX_CHARACTERS], text[:MAX_CHARACTERS]) for question, text in body.pairs]
    scores = await _in_batches(state, pairs, lambda pair: len(pair[0]) + len(pair[1]), state.reranker.score)
    return {"model": state.reranker.name, "scores": scores}


async def _info(request: Request):
    state = request.app.state
    return JSONResponse(
        {
            "embedding": {
                "name": state.embedder.name,
                "dimensions": state.embedder.dimensions,
                "min_similarity": state.embedder.spec["min_similarity"],
            },
            "reranker": {"name": state.reranker.name, "min_relevance": state.reranker.spec["min_relevance"]},
        }
    )


@contextlib.asynccontextmanager
async def _load(app):
    folder, threads = Path(os.environ.get("MODEL_DIR", "/models")), int(os.environ.get("AI_THREADS") or 0)
    app.state.embedder = Embedder(folder / "embedding", threads)
    app.state.reranker = Reranker(folder / "reranker", threads)
    app.state.lock = asyncio.Lock()
    yield


app = Starlette(
    lifespan=_load,
    routes=[
        Route("/info", _info),
        Route("/embed", _handler(EmbedRequest, _embed), methods=["POST"]),
        Route("/rerank", _handler(RerankRequest, _rerank), methods=["POST"]),
    ],
)
