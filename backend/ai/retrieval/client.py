"""HTTP clients of the retrieval services. Both are always local, so a proxy setting must never apply."""

from dataclasses import dataclass

import httpx

CONNECT_TIMEOUT = 3.0


class ServiceError(Exception):
    """A retrieval service failed or can't be reached."""


class _Service:
    label = ""

    def __init__(self, base_url: str, timeout: float = 60.0, transport=None):
        self._client = httpx.Client(
            base_url=base_url,
            timeout=httpx.Timeout(timeout, connect=CONNECT_TIMEOUT),
            transport=transport,
            trust_env=False,
        )

    def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ServiceError(f"{self.label} can't be reached ({type(exc).__name__}).") from exc
        if response.is_error and response.status_code != 404:
            raise ServiceError(f"{self.label} answered {response.status_code}: {response.text[:300]}")
        return response

    def _json(self, method: str, path: str, **kwargs) -> dict:
        response = self.request(method, path, **kwargs)
        if response.is_error:
            raise ServiceError(f"{self.label} does not know {path}: {response.text[:200]}")
        return response.json()


@dataclass(frozen=True)
class ModelInfo:
    embedding: str
    dimensions: int
    reranker: str
    # Below these, a passage has nothing to do with the question.
    min_similarity: float
    min_relevance: float

    @property
    def collection(self) -> str:
        """Each embedding model has its own index, because vectors of different models can't be compared."""
        return f"passages-{self.embedding}-{self.dimensions}"


class EncoderClient(_Service):
    label = "The AI service"
    BATCH = 64

    def info(self) -> ModelInfo:
        data = self._json("GET", "/info")
        embedding, reranker = data["embedding"], data["reranker"]
        return ModelInfo(
            embedding["name"],
            embedding["dimensions"],
            reranker["name"],
            embedding["min_similarity"],
            reranker["min_relevance"],
        )

    def embed(self, texts: list[str], kind: str) -> list[list[float]]:
        return self._batched("/embed", "texts", texts, "vectors", kind=kind)

    def rerank(self, pairs: list[tuple[str, str]]) -> list[float]:
        return self._batched("/rerank", "pairs", pairs, "scores")

    def _batched(self, path, name, items, result, **extra) -> list:
        values = []
        for start in range(0, len(items), self.BATCH):
            body = {name: items[start : start + self.BATCH], **extra}
            values += self._json("POST", path, json=body)[result]
        return values
