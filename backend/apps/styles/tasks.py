from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from . import analysis, terminology
from .models import StyleProfile

Analysis = StyleProfile.Analysis
LOST_AFTER = timedelta(minutes=2)
STALLED_AFTER = timedelta(minutes=30)


@shared_task(name="styles.analyze")
def analyze(profile_id: int):
    analysis.run(profile_id)


@shared_task(name="styles.check")
def check():
    """Runs every minute: picks up analyses that were lost by a restart, and reads new documents for terms."""
    now = timezone.now()
    StyleProfile.objects.filter(analysis=Analysis.RUNNING, analysis_at__lt=now - STALLED_AFTER).update(
        analysis=Analysis.QUEUED
    )
    lost = StyleProfile.objects.filter(analysis=Analysis.QUEUED, analysis_at__lt=now - LOST_AFTER)
    for pk in lost.values_list("pk", flat=True):
        analysis.run(pk)
    terminology.scan_pending()
