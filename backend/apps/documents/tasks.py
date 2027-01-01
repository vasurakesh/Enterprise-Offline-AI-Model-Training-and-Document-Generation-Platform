import logging
import shutil
import time
import uuid
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ai.documents.blocks import Extraction, ExtractionError, section_trails
from ai.documents.classify import classify
from ai.documents.metadata import find_date, find_details
from ai.documents.runner import run_extraction
from apps.audit.service import record
from apps.monitoring.events import publish
from apps.retrieval.indexing import request_index

from .models import Document, DocumentBlock, DocumentCategory, DocumentVersion

logger = logging.getLogger(__name__)
Status = DocumentVersion.Status


class VersionGone(Exception):
    """The document was deleted while it was being processed."""


def announce(version):
    """Tells browsers that a document moved on. It carries no title, because everyone with access to
    any document receives it; the interface loads the rest through the API, which checks access."""
    publish(
        "documents.view",
        "document",
        {
            "id": version.document_id,
            "version": version.number,
            "status": version.status,
            "step": version.step if version.status == Status.PROCESSING else "",
            "progress": version.progress,
        },
    )


@shared_task(name="documents.process")
def process_document(version_id: int):
    # Claim the version atomically, so a redelivered message can't process it twice.
    claimed = DocumentVersion.objects.filter(pk=version_id, status=Status.QUEUED).update(
        status=Status.PROCESSING, step="Starting", updated_at=timezone.now()
    )
    if not claimed:
        return
    version = DocumentVersion.objects.select_related("document", "created_by").get(pk=version_id)
    announce(version)
    last_report = 0.0

    def report(progress, step):
        nonlocal last_report
        if time.monotonic() - last_report < 1:
            return
        last_report = time.monotonic()
        version.progress, version.step = min(progress, 99), step[:200]
        updated = DocumentVersion.objects.filter(pk=version.pk).update(
            progress=version.progress, step=version.step, updated_at=timezone.now()
        )
        if not updated:
            raise VersionGone
        announce(version)

    # Temporary files stay next to the original: page pictures can be larger than the memory-backed /tmp.
    for pattern in ("new-*", "extract-*"):  # left behind by a worker that was killed
        for leftover in version.folder.glob(pattern):
            shutil.rmtree(leftover, ignore_errors=True)
    output = version.folder / f"new-{uuid.uuid4().hex[:8]}"
    try:
        output.mkdir()
        content = run_extraction(
            version.path,
            version.format,
            output,
            report=report,
            languages=settings.OCR_LANGUAGES,
            force_ocr=version.force_ocr,
            timeout=settings.DOCUMENT_TIMEOUT_MINUTES * 60,
            memory_bytes=settings.DOCUMENT_MEMORY_BYTES,
            max_pages=settings.DOCUMENT_MAX_PAGES,
            work_root=version.folder,
        )
        save_content(version, content, output)
    except (VersionGone, DocumentVersion.DoesNotExist, Document.DoesNotExist):
        shutil.rmtree(version.folder, ignore_errors=True)
        return
    except ExtractionError as exc:
        _fail(version, str(exc))
    except Exception:
        logger.exception("Processing of document version %s failed", version_id)
        _fail(version, "Processing failed unexpectedly. The worker log has the details.")
    finally:
        shutil.rmtree(output, ignore_errors=True)
    announce(version)


def _fail(version, message: str):
    version.status, version.error = Status.FAILED, message
    DocumentVersion.objects.filter(pk=version.pk).update(
        status=Status.FAILED, error=message, step="", updated_at=timezone.now()
    )
    if Document.objects.filter(pk=version.document_id).exists():
        record(None, "document.failed", version.document, actor=version.created_by, error=message[:500])


@transaction.atomic
def save_content(version: DocumentVersion, content: Extraction, output):
    """Stores the blocks, then fills in the document's empty fields."""
    document = Document.objects.select_for_update().get(pk=version.document_id)
    DocumentVersion.objects.select_for_update().get(pk=version.pk)
    first_time = version.processed_at is None

    version.blocks.all().delete()
    trails = section_trails(content.blocks)
    rows = (
        DocumentBlock(
            version=version,
            position=position,
            kind=block.kind,
            level=block.level,
            marker=block.marker[:40],
            text=block.text,
            page=block.page,
            section=trail,
            table=block.table.model_dump() if block.table else None,
            image=block.image,
            ocr=block.ocr,
        )
        for position, (block, trail) in enumerate(zip(content.blocks, trails, strict=True))
    )
    DocumentBlock.objects.bulk_create(rows, batch_size=500)

    version.page_count, version.page_kind = content.page_count, content.page_kind
    version.preview_count = content.preview_count
    version.ocr_pages, version.ocr_confidence = content.ocr_pages, content.ocr_confidence
    version.word_count = sum(len(block.text.split()) for block in content.blocks)
    version.headers, version.footers = content.headers, content.footers
    version.metadata = content.metadata | find_details(content.blocks)
    version.warnings = content.warnings
    version.status, version.step, version.progress, version.error = Status.READY, "", 100, ""
    version.processed_at = timezone.now()
    version.save()

    if first_time or document.current_version_id is None:
        document.current_version = version
    if document.current_version_id == version.pk:
        _describe(document, version, content)
    document.save()
    if document.current_version_id == version.pk:
        request_index(document.pk)

    shutil.rmtree(version.derived, ignore_errors=True)
    output.rename(version.derived)


def _describe(document: Document, version: DocumentVersion, content: Extraction):
    """Fills in fields from the content, leaving alone those a person has set."""
    details = version.metadata
    found = {
        "reference": details.get("reference", "")[:120],
        "author": _real_author(details.get("author", ""))[:200],
        "document_date": find_date(details.get("document_date", "")),
    }
    for name, value in found.items():
        if name not in document.manual_fields:
            setattr(document, name, value)
    if "category" not in document.manual_fields:
        categories = {item.slug: item for item in DocumentCategory.objects.all()}
        choice = classify(
            content.blocks, version.filename, [(slug, item.phrases) for slug, item in categories.items()]
        )
        document.category = categories[choice.category] if choice else None
        document.category_confidence = choice.confidence if choice else None
        document.category_evidence = choice.evidence if choice else []


def _real_author(name: str) -> str:
    """Programs often write their own name or a computer's default into the author field."""
    generic = {
        "python-docx",
        "openpyxl",
        "user",
        "admin",
        "administrator",
        "owner",
        "unknown",
        "microsoft office user",
    }
    return "" if name.strip().lower() in generic else name


@shared_task(name="documents.housekeeping")
def housekeeping():
    """Fails documents whose worker died, so that they can be retried."""
    cutoff = timezone.now() - timedelta(minutes=settings.DOCUMENT_TIMEOUT_MINUTES + 5)
    for version in DocumentVersion.objects.filter(status=Status.PROCESSING, updated_at__lt=cutoff):
        _fail(version, "The worker stopped while it was reading this document. Try again.")
        announce(version)
