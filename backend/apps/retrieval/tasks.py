import logging

from celery import shared_task

from ai.retrieval.client import ServiceError

from . import indexing
from .models import GraphEntity

logger = logging.getLogger(__name__)


@shared_task(name="retrieval.index_pending")
def index_pending():
    """Works through the documents that wait in the database. One message too many does no harm, and a
    lost one is made up for by `check`."""
    indexing.run_pending()


@shared_task(name="retrieval.check")
def check():
    """Runs every minute: picks up what was missed, for example while the AI service was down."""
    try:
        indexing.queue_outdated()
    except ServiceError:
        return  # the health page reports this
    indexing.run_pending()


@shared_task(name="retrieval.forget")
def forget(document_ids: list[int]):
    try:
        indexing.forget_documents(document_ids)
    except ServiceError as exc:
        logger.warning("Vectors of deleted documents stay until the next rebuild: %s", exc)


@shared_task(name="retrieval.housekeeping")
def housekeeping():
    """Removes names and terms that no document mentions any more."""
    GraphEntity.objects.filter(mentions=None).delete()


@shared_task(name="retrieval.rebuild")
def rebuild():
    indexing.rebuild()
    indexing.run_pending()
