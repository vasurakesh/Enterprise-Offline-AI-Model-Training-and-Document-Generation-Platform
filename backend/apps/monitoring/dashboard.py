"""Numbers behind the dashboard."""

from datetime import timedelta

from django.db import connection
from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncDay, TruncHour
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.model_registry.models import InferenceRecord, LLMModel, ModelJob
from apps.model_registry.registry import current_version, live_models

RANGES = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
SYSTEM_RANGES = {
    "1h": (timedelta(hours=1), 30),
    "24h": (timedelta(hours=24), 600),
    "7d": (timedelta(days=7), 3600),
}

# Figures the specification asks for that need a later phase. The dashboard names them instead of
# showing zeros that look like measurements.
PLANNED = [
    {"key": "documents", "label": "Documents and knowledge bases", "phase": 2},
    {"key": "vectors", "label": "Vector database", "phase": 3},
    {"key": "training", "label": "Training jobs", "phase": 5},
    {"key": "generation", "label": "Generated documents", "phase": 7},
]


def model_counts() -> dict:
    kinds = LLMModel.Kind
    return live_models().aggregate(
        installed=Count("id", filter=Q(kind=kinds.RUNTIME, is_present=True)),
        active=Count("id", filter=Q(is_active=True)),
        checkpoints=Count("id", filter=Q(kind=kinds.CHECKPOINT)),
        adapters=Count("id", filter=Q(kind=kinds.ADAPTER)),
        fine_tuned=Count("id", filter=Q(origin=LLMModel.Origin.FINE_TUNED)),
        storage_bytes=Sum("size_bytes", default=0),
    )


def default_model() -> dict | None:
    model = live_models().filter(is_default=True).first()
    if model is None:
        return None
    version = current_version(model)
    return {"id": model.pk, "name": model.name, "version": version.number if version else None}


def inference_stats(since, model_id=None) -> dict:
    records = InferenceRecord.objects.filter(created_at__gte=since)
    if model_id:
        records = records.filter(model_id=model_id)
    hourly = timezone.now() - since <= timedelta(hours=25)
    bucket = TruncHour("created_at") if hourly else TruncDay("created_at")
    numbers = {
        "requests": Count("id"),
        "failed": Count("id", filter=Q(succeeded=False)),
        "output_tokens": Sum("output_tokens", default=0),
        "tokens_per_second": Avg("tokens_per_second"),
        "first_token_ms": Avg("first_token_ms"),
    }
    return {
        "totals": records.aggregate(**numbers),
        "series": list(
            records.annotate(time=bucket)
            .values("time")
            .annotate(requests=Count("id"), output_tokens=Sum("output_tokens", default=0))
            .order_by("time")
        ),
        "by_model": list(
            records.values("model_id", "model__name").annotate(**numbers).order_by("-requests")[:20]
        ),
    }


def import_stats(since) -> dict:
    status = ModelJob.Status
    return ModelJob.objects.filter(created_at__gte=since).aggregate(
        succeeded=Count("id", filter=Q(status=status.SUCCEEDED)),
        failed=Count("id", filter=Q(status=status.FAILED)),
        running=Count("id", filter=Q(status__in=[status.QUEUED, status.RUNNING])),
    )


def recent_activity(user, limit=12) -> list[dict]:
    """Everyone's activity for auditors, otherwise only the caller's own."""
    entries = AuditLog.objects.select_related("actor")
    if not user.can("audit.view"):
        entries = entries.filter(actor=user)
    return [
        {
            "id": entry.pk,
            "time": entry.created_at,
            "actor": entry.actor.username if entry.actor else None,
            "action": entry.action,
            "target": entry.target_label,
        }
        for entry in entries[:limit]
    ]


def system_history(name: str) -> list[dict]:
    """Averages samples into fixed time buckets inside PostgreSQL."""
    span, seconds = SYSTEM_RANGES[name]
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT date_bin(make_interval(secs => %s), created_at, 'epoch') AS time,
                   avg(cpu_percent), avg(100.0 * ram_used / nullif(ram_total, 0)),
                   avg(gpu_percent), avg(100.0 * gpu_memory_used / nullif(gpu_memory_total, 0))
            FROM monitoring_systemsample WHERE created_at >= %s GROUP BY 1 ORDER BY 1
            """,
            [seconds, timezone.now() - span],
        )
        columns = ("time", "cpu", "ram", "gpu", "gpu_memory")
        return [
            {
                key: round(float(value), 1) if key != "time" and value is not None else value
                for key, value in zip(columns, row, strict=True)
            }
            for row in cursor.fetchall()
        ]
