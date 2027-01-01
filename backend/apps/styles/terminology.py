"""Suggests terms from the documents. Each person gets suggestions only from documents they can open."""

import logging
import time
from collections import Counter, defaultdict

from django.db import transaction
from django.db.models import Count, F, Q, Sum

from ai.style.derive import preferred
from ai.style.terms import find_term_uses, plain, term_key
from apps.documents.access import visible_documents
from apps.documents.models import Document
from apps.retrieval.connections import visible_entities
from apps.retrieval.models import GraphEntity

from .access import managed
from .models import Term, TermScan, TermUse

logger = logging.getLogger(__name__)
MAX_CHARACTERS = 400_000  # of each document
CANDIDATES, SUGGESTIONS = 600, 100


def _outdated():
    return Document.objects.filter(current_version__isnull=False).filter(
        Q(term_scan=None) | ~Q(term_scan__version=F("current_version"))
    )


def scan_pending(seconds=45) -> int:
    """Notes the word groups of documents that are new or have a new version."""
    started, done = time.monotonic(), 0
    for pk in list(_outdated().order_by("pk").values_list("pk", flat=True)[:2000]):
        if time.monotonic() - started > seconds:
            break
        scan(pk)
        done += 1
    return done


@transaction.atomic
def scan(document_id: int):
    document = Document.objects.select_for_update().filter(pk=document_id).first()
    if document is None or document.current_version_id is None:
        return
    lines, size = [], 0
    for text in document.current_version.blocks.exclude(kind__in=["table", "image"]).values_list(
        "text", flat=True
    ):
        lines.append(text)
        size += len(text)
        if size > MAX_CHARACTERS:
            break
    TermUse.objects.filter(document=document).delete()
    TermUse.objects.bulk_create(
        TermUse(document=document, key=term_key(label)[:120], label=label, count=count)
        for label, count in find_term_uses("\n".join(lines)).items()
    )
    TermScan.objects.update_or_create(document=document, defaults={"version_id": document.current_version_id})


def suggestions(user, search="") -> list[dict]:
    """Word groups and abbreviations of at least two documents that nobody has decided on yet. Those that
    are written in different ways come first, because they need a decision most."""
    decided = set(managed(user, Term.objects.all()).values_list("key", flat=True))
    decided |= set(Term.objects.filter(department=None).values_list("key", flat=True))
    found: dict[str, dict] = {}

    documents = visible_documents(user).values("pk")
    uses = TermUse.objects.filter(document__in=documents)
    groups = uses.values("key").annotate(documents=Count("document", distinct=True), uses=Sum("count"))
    if search:
        groups = groups.filter(key__in=uses.filter(label__icontains=search).values("key"))
    rows = list(groups.filter(documents__gte=2).order_by("-documents", "-uses", "key")[:CANDIDATES])
    rows = [row for row in rows if row["key"] not in decided]
    labels: dict[str, Counter] = defaultdict(Counter)
    for key, label, count in (
        uses.filter(key__in=[row["key"] for row in rows])
        .values_list("key", "label")
        .annotate(total=Sum("count"))
    ):
        labels[key][label] += count
    sizes = {row["key"]: row["documents"] for row in rows}
    for row in rows:
        key = row["key"]
        # A part of a longer group that is found in the same documents is only a fragment of it.
        if any(key != other and key in other and sizes[other] >= row["documents"] for other in sizes):
            continue
        term = preferred(labels[key])
        variants = {plain(label): label for label in sorted(labels[key]) if plain(label) != plain(term)}
        found[key] = {"term": term, "abbreviation": "", "avoid": sorted(variants.values())} | {
            "documents": row["documents"],
            "uses": row["uses"],
        }

    entities = visible_entities(user).filter(kind=GraphEntity.Kind.TERM).exclude(meaning="")
    if search:
        entities = entities.filter(Q(label__icontains=search) | Q(meaning__icontains=search))
    for entity in entities.order_by("-document_count", "label")[:CANDIDATES]:
        key = term_key(entity.meaning)
        if not key or key in decided:
            continue
        entry = found.setdefault(
            key, {"term": entity.meaning[:120], "avoid": [], "documents": entity.document_count, "uses": 0}
        )
        entry["abbreviation"] = entity.label[:20]
        entry["term"] = entity.meaning[:120]  # with the capitals of its explanation

    def order(item):
        return (not item["avoid"], not item["abbreviation"], -item["documents"], -item["uses"], item["term"])

    return sorted(found.values(), key=order)[:SUGGESTIONS]
