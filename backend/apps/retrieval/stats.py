from django.db.models import Count, Q, Sum

from ai.retrieval.client import ServiceError

from . import services
from .models import DocumentIndex

Status = DocumentIndex.Status


def index_stats() -> dict:
    """The state of the whole index, for administrators."""
    rows = DocumentIndex.objects.filter(document__current_version__isnull=False)
    numbers = rows.aggregate(
        indexed=Count("id", filter=Q(status=Status.READY)),
        waiting=Count("id", filter=Q(status__in=[Status.QUEUED, Status.RUNNING])),
        failed=Count("id", filter=Q(status=Status.FAILED)),
        passages=Sum("passage_count", default=0),
    )
    numbers |= {"embedding_model": None, "reranker": None, "dimensions": None, "vectors": None}
    try:
        info = services.model_info()
        numbers |= {
            "embedding_model": info.embedding,
            "reranker": info.reranker,
            "dimensions": info.dimensions,
            "vectors": services.vectors().count(info.collection),
        }
    except ServiceError:
        pass  # the health page says what is wrong
    return numbers
