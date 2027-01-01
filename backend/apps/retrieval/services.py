"""Access to the AI service and the vector database."""

from functools import lru_cache

from django.conf import settings
from django.core.cache import cache

from ai.retrieval.client import EncoderClient, ModelInfo
from ai.retrieval.qdrant import QdrantClient

_EPOCH = "retrieval:epoch"


@lru_cache(maxsize=1)
def encoder() -> EncoderClient:
    return EncoderClient(settings.AI_SERVICE_URL)


@lru_cache(maxsize=1)
def vectors() -> QdrantClient:
    return QdrantClient(settings.QDRANT_URL)


def model_info() -> ModelInfo:
    """Cached for a minute, because every search needs it."""
    return cache.get_or_set("retrieval:model", lambda: encoder().info(), 60)


def index_changed():
    """Makes cached search results unreachable."""
    cache.add(_EPOCH, 0, None)
    cache.incr(_EPOCH)


def index_epoch() -> int:
    return cache.get(_EPOCH, 0)
