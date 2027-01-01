"""Creating, versioning, reprocessing and deleting documents. Used by the views and the tasks."""

import hashlib
import logging
import shutil
from pathlib import PurePosixPath

from django.db import transaction
from django.db.models import Max

from ai.documents.blocks import ExtractionError
from ai.documents.formats import check_file
from apps.model_registry.models import Upload
from apps.retrieval.indexing import request_index
from apps.retrieval.tasks import forget

from .access import visible_documents
from .models import Document, DocumentVersion

logger = logging.getLogger(__name__)
Status = DocumentVersion.Status
BUSY = (Status.QUEUED, Status.PROCESSING)


class DocumentError(Exception):
    """The operation is not possible. The message is for the user."""


class DuplicateDocument(DocumentError):
    def __init__(self, document):
        super().__init__(f"This file is already in the repository as “{document.title}”.")
        self.document = document


def _hash(path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _remove_folder(version):
    shutil.rmtree(version.folder, ignore_errors=True)


def _start(version):
    from .tasks import process_document

    transaction.on_commit(lambda: process_document.delay(version.pk))


def _take_upload(user, upload_id) -> tuple[Upload, str, str]:
    """Checks a finished upload. Returns it with its format and hash."""
    upload = Upload.objects.select_for_update().filter(pk=upload_id, user=user).first()
    if upload is None or not upload.is_complete or not upload.path.is_file():
        raise DocumentError("The upload is no longer available. Upload the file again.")
    try:
        key = check_file(upload.path, upload.filename)
    except ExtractionError as exc:
        raise DocumentError(str(exc)) from exc
    return upload, key, _hash(upload.path)


def _store(document, upload, key, digest, *, user, number, note="") -> DocumentVersion:
    version = DocumentVersion(
        document=document,
        number=number,
        note=note,
        filename=upload.filename,
        format=key,
        size_bytes=upload.size,
        sha256=digest,
        created_by=user,
    )
    version.folder.mkdir(parents=True)
    try:
        shutil.move(upload.path, version.path)
        # Its own savepoint, so that a database error is seen here and the file is not left behind.
        with transaction.atomic():
            version.save()
            document.latest_version = version
            document.save(update_fields=["latest_version", "updated_at"])
            upload.delete()
    except BaseException:
        _remove_folder(version)
        raise
    _start(version)
    return version


@transaction.atomic
def create_document(user, upload_id, *, allow_duplicate=False, **fields) -> Document:
    """`fields` are model fields, plus `shared_departments`, already checked for access."""
    upload, key, digest = _take_upload(user, upload_id)
    if not allow_duplicate:
        # Only among documents the user can see: others must not learn that a file exists.
        existing = visible_documents(user).filter(versions__sha256=digest).first()
        if existing:
            # The upload stays for now, because the user may decide to add the file anyway.
            raise DuplicateDocument(existing)
    shared = fields.pop("shared_departments", [])
    title = fields.pop("title", "") or PurePosixPath(upload.filename).stem.replace("_", " ").strip()
    manual = [name for name in ("category", "reference", "author", "document_date") if fields.get(name)]
    document = Document.objects.create(
        owner=user, title=title[:300] or upload.filename, manual_fields=manual, **fields
    )
    document.shared_departments.set(shared)
    _store(document, upload, key, digest, user=user, number=1)
    return document


@transaction.atomic
def add_version(document, user, upload_id, note="") -> DocumentVersion:
    document = Document.objects.select_for_update().get(pk=document.pk)
    upload, key, digest = _take_upload(user, upload_id)
    same = document.versions.filter(sha256=digest).first()
    if same:
        raise DocumentError(f"This file is identical to version {same.number}.")
    number = document.versions.aggregate(Max("number"))["number__max"] + 1
    return _store(document, upload, key, digest, user=user, number=number, note=note)


@transaction.atomic
def reprocess(version, *, force_ocr=False) -> DocumentVersion:
    version = DocumentVersion.objects.select_for_update().get(pk=version.pk)
    if version.status in BUSY:
        raise DocumentError("This document is already being processed.")
    if not version.path.is_file():
        raise DocumentError("The original file is missing on the server.")
    version.status, version.step, version.progress, version.error = Status.QUEUED, "", 0, ""
    version.force_ocr = force_ocr
    version.save()
    _start(version)
    return version


@transaction.atomic
def make_current(document, version):
    if version.processed_at is None:
        raise DocumentError("Only a version that was read successfully can be used.")
    document.current_version = version
    document.save(update_fields=["current_version", "updated_at"])
    request_index(document.pk)


@transaction.atomic
def delete_document(document):
    versions, document_id = list(document.versions.all()), document.pk
    document.delete()
    transaction.on_commit(lambda: forget.delay([document_id]))
    # After the commit, so that a rollback can't leave rows without files.
    transaction.on_commit(lambda: [_remove_folder(version) for version in versions])
