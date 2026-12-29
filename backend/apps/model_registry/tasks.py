import logging
import time
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from ai.ollama import OllamaError, OllamaUnavailable
from apps.audit.service import record
from apps.monitoring.events import publish

from .importing import Importer
from .models import ModelJob, Upload
from .registry import ModelOperationError, sync_from_ollama
from .serializers import ModelJobSerializer

logger = logging.getLogger(__name__)
# Creating a model in Ollama can be silent for up to CREATE_TIMEOUT (one hour).
STALLED_AFTER = timedelta(minutes=75)


def announce(job: ModelJob):
    publish("models.manage", "model_job", ModelJobSerializer(job).data)


@shared_task(name="model_registry.import")
def run_import(job_id: int):
    # Claim the job atomically, so a redelivered message can't run it twice.
    claimed = ModelJob.objects.filter(pk=job_id, status=ModelJob.Status.QUEUED).update(
        status=ModelJob.Status.RUNNING, step="Starting", updated_at=timezone.now()
    )
    if not claimed:
        return
    job = ModelJob.objects.select_related("created_by").get(pk=job_id)
    last_report = 0.0

    def report(progress, step):
        nonlocal last_report
        if time.monotonic() - last_report < 0.5 and step == job.step:
            return
        last_report = time.monotonic()
        job.progress, job.step = min(progress, 99), step
        job.save(update_fields=["progress", "step", "updated_at"])
        announce(job)

    try:
        job.model = Importer(job, report).run()
        job.status, job.progress, job.step = ModelJob.Status.SUCCEEDED, 100, "Done"
    except (ModelOperationError, OllamaError) as exc:
        job.status, job.error = ModelJob.Status.FAILED, str(exc)
    except Exception:
        logger.exception("Import job %s failed", job_id)
        job.status = ModelJob.Status.FAILED
        job.error = "The import failed unexpectedly. The worker log has the details."
    job.finished_at = timezone.now()
    job.save()
    succeeded = job.status == ModelJob.Status.SUCCEEDED
    record(
        None,
        "model.imported" if succeeded else "model.import_failed",
        job.model,
        actor=job.created_by,
        label=job.name,
        job=job.pk,
        **({} if succeeded else {"error": job.error[:500]}),
    )
    announce(job)


@shared_task(name="model_registry.sync")
def sync():
    try:
        result = sync_from_ollama()
    except OllamaUnavailable:
        return  # the health page reports this; no need to log it every minute
    if result["added"] or result["missing"]:
        publish("models.view", "models_changed", {})


@shared_task(name="model_registry.housekeeping")
def housekeeping():
    """Fails jobs whose worker died, and removes uploads nobody finished or used."""
    now = timezone.now()
    ModelJob.objects.filter(status=ModelJob.Status.RUNNING, updated_at__lt=now - STALLED_AFTER).update(
        status=ModelJob.Status.FAILED, error="The worker stopped during this import.", finished_at=now
    )
    busy = set()
    for source in ModelJob.objects.filter(
        Q(status=ModelJob.Status.QUEUED) | Q(status=ModelJob.Status.RUNNING)
    ).values_list("source", flat=True):
        busy.update(source.get("uploads", []))
    cutoff = now - timedelta(hours=settings.UPLOAD_TTL_HOURS)
    for upload in Upload.objects.filter(updated_at__lt=cutoff).exclude(pk__in=busy):
        upload.path.unlink(missing_ok=True)
        upload.delete()
