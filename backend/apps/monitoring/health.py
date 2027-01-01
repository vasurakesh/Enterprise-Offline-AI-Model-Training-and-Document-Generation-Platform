"""Checks every service the platform needs. Used by the API and by `manage.py healthcheck`."""

import shutil
import tempfile
import time
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from apps.model_registry import registry
from apps.retrieval import services
from config.celery import app as celery

from .models import SystemSample

OK, WARNING, FAILED = "ok", "warning", "failed"


def _database():
    executor = MigrationExecutor(connection)
    pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
    if pending:
        return FAILED, f"{len(pending)} migrations have not been applied."
    return OK, f"PostgreSQL {connection.pg_version // 10000}"


def _redis():
    token = uuid.uuid4().hex
    cache.set("health", token, 30)
    if cache.get("health") != token:
        return FAILED, "A value written to Redis could not be read back."
    return OK, "Reads and writes work."


def _worker():
    # A fresh sample proves the scheduler, the queue, the worker and the database together.
    last = SystemSample.objects.order_by("-created_at").values_list("created_at", flat=True).first()
    if last is None:
        return WARNING, "No background task has run yet. This is normal in the first minute."
    age = timezone.now() - last
    if age > timedelta(seconds=settings.METRIC_INTERVAL_SECONDS * 6):
        return FAILED, f"The last background task ran {int(age.total_seconds())} seconds ago."
    return OK, "Background tasks are running."


def _answers(worker: str) -> bool:
    # Workers answer even while they are busy with a long task.
    answers = celery.control.ping(timeout=1)
    return any(name.startswith(f"{worker}@") for answer in answers for name in answer)


def _document_worker():
    if _answers("documents"):
        return OK, "Uploaded documents are being processed."
    return FAILED, "The document worker does not answer, so uploaded documents wait."


def _index_worker():
    if _answers("index"):
        return OK, "Documents are being made searchable."
    return FAILED, "The index worker does not answer, so new documents can't be found by search."


def _search_models():
    info = services.encoder().info()  # not the cached one
    return OK, f"{info.embedding} and {info.reranker} are loaded."


def _vector_database():
    return OK, f"Qdrant {services.vectors().version()}"


def _ollama():
    return OK, f"Ollama {registry.client(timeout=5).version()}"


def _storage():
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=settings.DATA_DIR) as probe:
        probe.write(b"ok")
    free = shutil.disk_usage(settings.DATA_DIR).free
    text = f"{free / 1024**3:.0f} GB free."
    return (WARNING if free < settings.MIN_FREE_DISK_BYTES * 2 else OK), text


def _model_folder():
    if (settings.OLLAMA_MODELS_DIR / "blobs").is_dir():
        return OK, "Ollama's model folder is readable, so weights can be exported."
    return WARNING, "Ollama's model folder is not mounted. Models run, but weights can't be exported."


CHECKS = {
    "database": ("Database", _database, True),
    "redis": ("Queue and cache", _redis, True),
    "worker": ("Background worker", _worker, True),
    "document_worker": ("Document worker", _document_worker, True),
    "index_worker": ("Index worker", _index_worker, True),
    "search_models": ("Search models", _search_models, True),
    "vector_database": ("Vector database", _vector_database, True),
    "ollama": ("Ollama", _ollama, True),
    "storage": ("File storage", _storage, True),
    "model_folder": ("Model export folder", _model_folder, False),
}


def run_checks() -> dict:
    results = []
    for key, (label, check, required) in CHECKS.items():
        started = time.monotonic()
        try:
            state, detail = check()
        except Exception as exc:  # any failure is the answer to a health check
            state, detail = FAILED, f"{type(exc).__name__}: {exc}"[:300]
        results.append(
            {
                "key": key,
                "label": label,
                "state": state,
                "detail": detail,
                "required": required,
                "ms": int((time.monotonic() - started) * 1000),
            }
        )
    healthy = all(item["state"] != FAILED for item in results if item["required"])
    return {"healthy": healthy, "checks": results}
