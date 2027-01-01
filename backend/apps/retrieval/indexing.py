"""Keeps the search index in step with the documents."""

import logging
import re
from array import array
from collections import defaultdict
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from ai.retrieval.client import ServiceError
from ai.retrieval.graph import find_links, find_names, find_terms, name_entity, normalize_title
from ai.retrieval.keywords import code_key, passage_weights
from ai.retrieval.passages import build_passages
from apps.documents.models import Document
from apps.monitoring.events import publish

from . import services
from .models import DocumentIndex, DocumentLink, EntityMention, GraphEntity, Passage

logger = logging.getLogger(__name__)
Status = DocumentIndex.Status
EMBED_BATCH = 64
UPSERT_BATCH = 200
STALLED_AFTER = timedelta(minutes=30)


def request_index(document_id: int):
    """Asks for a document to be indexed, or indexed again. Call it inside the transaction of the change."""
    from .tasks import index_pending

    _, created = DocumentIndex.objects.get_or_create(document_id=document_id)
    if not created:
        DocumentIndex.objects.filter(document_id=document_id).update(
            status=Status.QUEUED, revision=F("revision") + 1, error="", updated_at=timezone.now()
        )
    transaction.on_commit(lambda: index_pending.delay())


def forget_documents(document_ids: list[int]):
    """Removes the vectors of deleted documents. Search already ignores them, because their passages are
    gone from the database."""
    services.vectors().delete_documents(services.model_info().collection, document_ids)
    services.index_changed()


def announce(index: DocumentIndex):
    data = {"id": index.document_id, "status": index.status, "passages": index.passage_count}
    publish("documents.view", "document_index", data)


# ---------------------------------------------------------------- the work list


def claim_next() -> DocumentIndex | None:
    with transaction.atomic():
        index = (
            DocumentIndex.objects.select_for_update(skip_locked=True, of=("self",))
            .filter(status=Status.QUEUED)
            .order_by("updated_at")
            .first()
        )
        if index:
            index.status = Status.RUNNING
            index.save(update_fields=["status", "updated_at"])
    return index


def run_pending() -> int:
    """Indexes until nothing is waiting. When a service is down, the rest waits for the next run."""
    done = 0
    while index := claim_next():
        try:
            index_document(index)
        except ServiceError as exc:
            logger.warning("Indexing waits: %s", exc)
            _finish(index, status=Status.QUEUED, error=str(exc)[:1000])
            break
        except Exception:
            logger.exception("Indexing document %s failed", index.document_id)
            _finish(
                index, status=Status.FAILED, error="Indexing failed. The index worker's log has the details."
            )
        done += 1
    return done


def _finish(index, **values) -> bool:
    """Saves the outcome, unless the document changed in the meantime."""
    return bool(
        DocumentIndex.objects.filter(pk=index.pk, revision=index.revision).update(
            updated_at=timezone.now(), **values
        )
    )


def queue_outdated() -> int:
    """Finds documents that were never indexed, were indexed with another model, or whose worker died."""
    info = services.model_info()
    model = info.embedding
    now = timezone.now()
    filled = DocumentIndex.objects.filter(status=Status.READY, embedding_model=model, passage_count__gt=0)
    if filled.exists() and not services.vectors().count(info.collection):
        # The vectors are gone, for example after the database was restored on a new machine.
        filled.update(status=Status.QUEUED, revision=F("revision") + 1, updated_at=now)
    missing = Document.objects.filter(current_version__isnull=False, index=None).values_list("pk", flat=True)
    rows = [DocumentIndex(document_id=pk) for pk in missing]
    DocumentIndex.objects.bulk_create(rows, ignore_conflicts=True, batch_size=500)
    outdated = DocumentIndex.objects.filter(
        Q(status=Status.RUNNING, updated_at__lt=now - STALLED_AFTER)
        | Q(status=Status.READY) & ~Q(embedding_model=model)
        | Q(status=Status.READY) & ~Q(version=F("document__current_version"))
    ).values_list("pk", flat=True)
    changed = DocumentIndex.objects.filter(pk__in=list(outdated)).update(
        status=Status.QUEUED, revision=F("revision") + 1, updated_at=now
    )
    return len(rows) + changed


def rebuild():
    """Empties the vector index and queues every document."""
    info, client = services.model_info(), services.vectors()
    for name in client.collections():
        if name.startswith("passages-"):  # also those of models that are no longer used
            client.drop_collection(name)
    client.ensure_collection(info.collection, info.dimensions)
    DocumentIndex.objects.update(
        status=Status.QUEUED, revision=F("revision") + 1, error="", updated_at=timezone.now()
    )
    queue_outdated()
    services.index_changed()


# ---------------------------------------------------------------- one document


def index_document(index: DocumentIndex):
    document = Document.objects.select_related("current_version").get(pk=index.document_id)
    version = document.current_version
    if version is None:
        _finish(index, status=Status.FAILED, error="No version of this document has been read.")
        return
    info, client = services.model_info(), services.vectors()
    client.ensure_collection(info.collection, info.dimensions)

    limit = settings.MAX_PASSAGES_PER_DOCUMENT
    blocks = version.blocks.iterator(chunk_size=2000)
    found = build_passages(blocks, title=document.title, reference=document.reference, limit=limit)
    # Packed, because a large document has millions of numbers.
    meaning: list[array] = []
    for start in range(0, len(found), EMBED_BATCH):
        texts = [item.indexed_text for item in found[start : start + EMBED_BATCH]]
        meaning += [array("f", vector) for vector in services.encoder().embed(texts, "passage")]
        # Shows that the worker is alive, and stops early when the document changed or was deleted.
        if not _finish(index, status=Status.RUNNING):
            return

    with transaction.atomic():
        current = (
            DocumentIndex.objects.select_for_update().filter(pk=index.pk, revision=index.revision).first()
        )
        if current is None:
            return
        Passage.objects.filter(document=document).delete()
        rows = Passage.objects.bulk_create(
            [
                Passage(
                    document=document,
                    version=version,
                    position=position,
                    group=item.group,
                    kind=item.kind,
                    context=item.context,
                    text=item.text,
                    section=item.section,
                    page=item.page,
                    page_end=item.page_end,
                    first_block=item.first_block,
                    last_block=item.last_block,
                    tokens=item.tokens,
                )
                for position, item in enumerate(found)
            ],
            batch_size=1000,
        )
        _connect(document, rows)
        # Before the commit: if it fails, the old passages stay. Points without a passage are ignored.
        for start in range(0, len(rows), UPSERT_BATCH):
            client.upsert(
                info.collection,
                [
                    {
                        "id": row.pk,
                        "document": document.pk,
                        "version": version.pk,
                        "vector": list(vector),
                        "words": passage_weights(f"{row.context}\n{row.text}"),
                    }
                    for row, vector in zip(
                        rows[start : start + UPSERT_BATCH], meaning[start : start + UPSERT_BATCH], strict=True
                    )
                ],
            )
        current.version, current.status, current.error = version, Status.READY, ""
        current.embedding_model, current.passage_count = info.embedding, len(rows)
        current.is_partial = len(rows) >= limit
        current.reference_key = code_key(document.reference)[:120]
        current.title_key = normalize_title(document.title)[:300]
        current.indexed_at = timezone.now()
        current.save()
    client.delete_documents(info.collection, [document.pk], keep=[row.pk for row in rows])
    services.index_changed()
    announce(current)


def _connect(document: Document, passages: list[Passage]):
    """Records the names, terms and references in new passages."""
    counts: dict = defaultdict(dict)  # entity -> {passage: count}
    terms, links = {}, []
    for passage in passages:
        for label, count in find_names(passage.text).items():
            entity = name_entity(label)
            counts[entity][passage.pk] = counts[entity].get(passage.pk, 0) + count
        terms |= {(item.key, item.meaning.lower()): item for item in find_terms(passage.text)}
        for link in find_links(passage.text, document.reference):
            links.append(
                DocumentLink(
                    document=document,
                    passage=passage,
                    kind=link.kind,
                    target=link.text,
                    target_key=link.key,
                    target_words="" if link.key else normalize_title(link.text),
                    sentence=link.sentence,
                )
            )
    # An abbreviation counts wherever the document uses it, not only where it is explained.
    for term in terms.values():
        pattern = re.compile(rf"\b{re.escape(term.label)}s?\b|\b{re.escape(term.meaning)}\b")
        for passage in passages:
            if count := len(pattern.findall(passage.text)):
                counts[term][passage.pk] = count
    DocumentLink.objects.bulk_create(_without_repeats(links), batch_size=500)

    entities = {item: (item.kind, item.key, item.meaning[:300]) for item in counts}
    GraphEntity.objects.bulk_create(
        [
            GraphEntity(kind=item.kind, key=item.key, label=item.label, meaning=item.meaning[:300])
            for item in sorted(entities, key=lambda item: entities[item])  # one order, so no deadlocks
        ],
        ignore_conflicts=True,
        batch_size=500,
    )
    ids = {}
    keys = sorted({key for _, key, _ in entities.values()})
    for start in range(0, len(keys), 1000):
        for row in GraphEntity.objects.filter(key__in=keys[start : start + 1000]):
            ids[row.kind, row.key, row.meaning] = row.pk
    mentions: dict[tuple[int, int], int] = defaultdict(int)
    for item, places in counts.items():
        for passage_id, count in places.items():
            mentions[ids[entities[item]], passage_id] += count
    EntityMention.objects.bulk_create(
        [EntityMention(entity_id=e, passage_id=p, count=count) for (e, p), count in mentions.items()],
        batch_size=1000,
    )


def _without_repeats(links: list[DocumentLink]) -> list[DocumentLink]:
    """One link for each kind and target. A number in every page footer is one connection, not fifty. A plain
    mention is left out when the same document is also superseded or amended."""
    special = {link.target_key for link in links if link.target_key and link.kind != "references"}
    kept = {}
    for link in links:
        if link.kind == "references" and link.target_key in special:
            continue
        kept.setdefault((link.kind, link.target_key or link.target_words), link)
    return list(kept.values())
