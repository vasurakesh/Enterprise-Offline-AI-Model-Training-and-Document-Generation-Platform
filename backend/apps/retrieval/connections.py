"""Relationships between documents, always from the point of view of one user.

Who is meant by "supersedes circular HR/POL/2023/4" is looked up among the documents the user can open. So
nobody learns from a link that a document exists which they can't see.
"""

from collections import defaultdict

from django.db.models import CharField, Count, F, Q, Value
from django.db.models.functions import Concat

from ai.retrieval.client import ServiceError
from apps.documents.access import visible_documents

from . import services
from .models import DocumentIndex, DocumentLink, GraphEntity, Passage

Kind = DocumentLink.Kind
MIN_TITLE_WORDS = 2
SIMILAR_FROM = 0.75  # cosine similarity below this says little about two documents


def _indexes(user):
    """The index rows of what the user can open. Links of replaced versions are gone, so these are current."""
    return DocumentIndex.objects.filter(document__in=visible_documents(user).values("pk"))


def _padded(field):
    """Surrounds words with spaces, so that only whole words match."""
    return Concat(Value(" "), field, Value(" "), output_field=CharField())


def resolve(user, links) -> dict[int, list[int]]:
    """Link id -> the documents it means, among those the user can open."""
    indexes, found = _indexes(user), defaultdict(list)
    keys = {link.target_key for link in links if link.target_key}
    by_key = defaultdict(list)
    for key, document in indexes.filter(reference_key__in=keys).values_list("reference_key", "document_id"):
        by_key[key].append(document)
    for link in links:
        if link.target_key:
            matches = by_key[link.target_key]
        else:
            words = Value(f" {link.target_words} ", output_field=CharField())
            named = indexes.filter(title_key__contains=" ").alias(words=words)
            matches = named.filter(words__contains=_padded(F("title_key"))).values_list(
                "document_id", flat=True
            )
        found[link.pk] = [pk for pk in matches if pk != link.document_id]
    return found


def links_to(user, document_ids) -> list[tuple[DocumentLink, int]]:
    """Links in other documents that mean one of these, each with the document it means."""
    visible = visible_documents(user).values("pk")
    result = []
    targets = _indexes(user).filter(document__in=document_ids)
    for index in targets:
        condition = Q()
        if index.reference_key:
            condition |= Q(target_key=index.reference_key)
        if len(index.title_key.split()) >= MIN_TITLE_WORDS:
            condition |= Q(target_key="", padded__contains=f" {index.title_key} ")
        if not condition:
            continue
        rows = (
            DocumentLink.objects.alias(padded=_padded(F("target_words")))
            .filter(condition, document__in=visible)
            .exclude(document=index.document_id)
            .select_related("passage")
        )
        result += [(link, index.document_id) for link in rows[:200]]
    return result


def superseded_by(user, document_ids) -> dict[int, int]:
    """Document id -> the document that replaces it."""
    found = {
        target: link.document_id
        for link, target in links_to(user, document_ids)
        if link.kind == Kind.SUPERSEDES
    }
    own = list(DocumentLink.objects.filter(document__in=document_ids, kind=Kind.SUPERSEDED_BY))
    resolved = resolve(user, own)
    for link in own:
        for target in resolved[link.pk][:1]:
            found.setdefault(link.document_id, target)
    # Two documents that claim to replace each other are left for people to sort out.
    return {old: new for old, new in found.items() if found.get(new) != old}


def neighbours(user, document_ids) -> list[tuple[int, int, DocumentLink]]:
    """Every link from or to these documents: (the one of these, the other document, the link)."""
    own = list(DocumentLink.objects.filter(document__in=document_ids)[:200])
    resolved = resolve(user, own)
    found = [(link.document_id, target, link) for link in own for target in resolved[link.pk]]
    return found + [(target, link.document_id, link) for link, target in links_to(user, document_ids)]


def similar_documents(user, document, limit=5) -> list[tuple[int, float]]:
    examples = list(Passage.objects.filter(document=document).values_list("pk", flat=True)[:100])
    versions = list(
        visible_documents(user)
        .filter(current_version__isnull=False)
        .exclude(pk=document.pk)
        .values_list("current_version", flat=True)
    )
    if not examples or not versions:
        return []
    found = services.vectors().similar_documents(services.model_info().collection, examples, versions, limit)
    return [(pk, score) for pk, score in found if score >= SIMILAR_FROM]


def visible_passages(user):
    return Passage.objects.filter(
        document__in=visible_documents(user).values("pk"), version=F("document__current_version")
    )


def visible_entities(user):
    """Entities with the number of documents in which this user can find them."""
    seen = Q(passages__in=visible_passages(user).values("pk"))
    return GraphEntity.objects.annotate(
        document_count=Count("passages__document", filter=seen, distinct=True)
    ).filter(document_count__gt=0)


def document_connections(user, document) -> dict:
    """Everything the document page shows about a document's surroundings."""
    own = list(document.links.select_related("passage"))
    resolved = resolve(user, own)
    incoming = links_to(user, [document.pk])
    try:
        similar = similar_documents(user, document)
    except ServiceError:
        similar = []
    ids = {pk for targets in resolved.values() for pk in targets}
    ids |= {link.document_id for link, _ in incoming} | {pk for pk, _ in similar}
    cards = {
        item.pk: {"id": item.pk, "title": item.title, "reference": item.reference}
        for item in visible_documents(user).filter(pk__in=ids)
    }
    shared = (
        visible_entities(user)
        .filter(passages__document=document)
        .order_by("-document_count", "label")
        .distinct()
    )
    return {
        "mentions": [
            {
                "kind": link.kind,
                "target": link.target,
                "sentence": link.sentence,
                "page": link.passage.page,
                "position": link.passage.first_block,
                "documents": [cards[pk] for pk in resolved[link.pk] if pk in cards],
            }
            for link in own
        ],
        "mentioned_by": [
            {
                "kind": link.kind,
                "sentence": link.sentence,
                "page": link.passage.page,
                "position": link.passage.first_block,
                "document": cards[link.document_id],
            }
            for link, _ in incoming
            if link.document_id in cards
        ],
        "similar": [{**cards[pk], "similarity": round(score, 2)} for pk, score in similar if pk in cards],
        "entities": [entity_card(item) for item in shared[:30]],
    }


def entity_card(entity) -> dict:
    return {
        "id": entity.pk,
        "kind": entity.kind,
        "label": entity.label,
        "meaning": entity.meaning,
        "document_count": entity.document_count,
    }


def entity_detail(user, entity) -> dict:
    """Where an entity is mentioned, and what is mentioned together with it."""
    passages = visible_passages(user).filter(entities=entity).select_related("document")
    documents: dict[int, dict] = {}
    for passage in passages.order_by("document_id", "position")[:2000]:
        item = documents.setdefault(
            passage.document_id,
            {"id": passage.document_id, "title": passage.document.title, "passages": 0, "examples": []},
        )
        item["passages"] += 1
        if len(item["examples"]) < 2:
            item["examples"].append(
                {"text": passage.text[:300], "page": passage.page, "position": passage.first_block}
            )
    together = (
        GraphEntity.objects.filter(passages__in=passages.order_by().values("pk"))
        .exclude(pk=entity.pk)
        .annotate(shared=Count("passages", distinct=True))
        .order_by("-shared", "label")[:20]
    )
    return {
        "documents": sorted(documents.values(), key=lambda item: -item["passages"]),
        "together": [
            {"id": e.pk, "kind": e.kind, "label": e.label, "meaning": e.meaning, "shared": e.shared}
            for e in together
        ],
    }
