"""Document figures for the dashboard, limited to what the user can open."""

from django.db.models import Count, Q, Sum

from .access import visible_documents, visible_knowledge_bases
from .models import DocumentVersion
from .service import BUSY

Status = DocumentVersion.Status


def document_stats(user) -> dict:
    documents = visible_documents(user)
    totals = documents.aggregate(
        total=Count("id"),
        processed=Count("id", filter=Q(current_version__isnull=False)),
        processing=Count("id", filter=Q(latest_version__status__in=BUSY)),
        searchable=Count("id", filter=Q(index__status="ready")),
        failed=Count("id", filter=Q(latest_version__status=Status.FAILED)),
        words=Sum("current_version__word_count", default=0),
        storage_bytes=Sum("latest_version__size_bytes", default=0),
    )
    categories = documents.values("category", "category__name").annotate(count=Count("id"))
    return {
        **totals,
        "knowledge_bases": visible_knowledge_bases(user).count(),
        "by_category": [
            {"id": row["category"], "name": row["category__name"], "count": row["count"]}
            for row in categories.order_by("-count", "category__name")[:12]
        ],
    }
