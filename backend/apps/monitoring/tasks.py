from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .events import publish
from .hardware import read_system
from .models import SystemSample
from .serializers import SystemSampleSerializer


@shared_task(name="monitoring.sample_system")
def sample_system():
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    sample = SystemSample.objects.create(**read_system())
    publish("system.view", "system_sample", SystemSampleSerializer(sample).data)


@shared_task(name="monitoring.prune")
def prune():
    cutoff = timezone.now() - timedelta(days=settings.METRIC_RETENTION_DAYS)
    SystemSample.objects.filter(created_at__lt=cutoff).delete()
