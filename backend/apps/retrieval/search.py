"""Hybrid retrieval: meaning and exact words, then connections, then reranking.

Access is enforced twice. Qdrant only searches the versions the user may read, and the passages are then
loaded from PostgreSQL through the same rule. The database decides; the index only makes proposals.
"""

import hashlib
import json
import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from django.core.cache import cache
from django.db.models import Q

from ai.retrieval import planner, qdrant
from ai.retrieval.client import ServiceError
from ai.retrieval.graph import find_codes, normalize_title
from ai.retrieval.keywords import code_key, query_weights
from ai.retrieval.planner import Plan
from apps.documents.access import visible_documents, visible_knowledge_bases
from apps.documents.models import KnowledgeBaseDocument

from . import connections, services
from .models import DocumentIndex, GraphEntity, Passage

logger = logging.getLogger(__name__)
PER_SEARCH = 40  # results taken from each index for each query
CANDIDATES = 40  # passages that are reranked
LINKED_PASSAGES = 12  # of those, how many connections may add
RRF = 60  # the usual constant of reciprocal rank fusion
CACHE_SECONDS = 600
LESS_LIKELY = 0.85  # for superseded documents, and for others when the question names one by number
CONFIDENT = 0.3  # relevance from which the reranking model needs no second opinion
CLOSE_PASSAGES = 4
MAX_COMPARED = 4


@dataclass
class Scope:
    """What the user narrowed the search to. Empty lists mean everything they can open."""

    knowledge_bases: list[int] = field(default_factory=list)
    documents: list[int] = field(default_factory=list)
    categories: list[int] = field(default_factory=list)
    departments: list[int] = field(default_factory=list)
    date_from: date | None = None
    date_to: date | None = None

    def apply(self, user):
        documents = visible_documents(user).filter(current_version__isnull=False)
        if self.knowledge_bases:
            entries = KnowledgeBaseDocument.objects.filter(
                knowledge_base__in=visible_knowledge_bases(user).filter(pk__in=self.knowledge_bases)
            )
            documents = documents.filter(pk__in=entries.values("document"))
        if self.documents:
            documents = documents.filter(pk__in=self.documents)
        if self.categories:
            documents = documents.filter(category__in=self.categories)
        if self.departments:
            documents = documents.filter(department__in=self.departments)
        if self.date_from:
            documents = documents.filter(document_date__gte=self.date_from)
        if self.date_to:
            documents = documents.filter(document_date__lte=self.date_to)
        return documents


@dataclass
class Hit:
    passage: Passage
    # From 0 to 1, as judged by the reranking model. None when it was not available.
    relevance: float | None
    # How close the vectors of question and passage are, from 0 to 1. 0 when only words matched.
    similarity: float
    found_by: list[str]  # meaning, words, connection
    via: str = ""  # for connections: how the document is connected
    superseded_by: dict | None = None


@dataclass
class Result:
    plan: Plan
    hits: list[Hit]
    searched_documents: int
    notices: list[str] = field(default_factory=list)
    ms: int = 0

    @property
    def is_judged(self) -> bool:
        return all(hit.relevance is not None for hit in self.hits)

    def relevant(self) -> list[Hit]:
        """What an answer may rest on, best first. Empty when the documents say nothing about it."""
        info = services.model_info()
        # A question about connections is answered by the connection itself.
        linked = [hit for hit in self.hits if hit.via and self.plan.intent == planner.CONNECTIONS]
        good = [hit for hit in self.hits if (hit.relevance or 0) >= info.min_relevance]
        if not good or good[0].relevance < CONFIDENT:
            # Reranking models sometimes miss a passage that says the same in other words, such as
            # "by air" for "a flight". The vectors are a second opinion, but a less exact one.
            close = [hit for hit in self.hits if hit.similarity >= info.min_similarity]
            good += [hit for hit in close[:CLOSE_PASSAGES] if hit not in good]
        return [hit for hit in self.hits if hit in good or hit in linked]


@dataclass
class _Candidate:
    score: float = 0.0
    similarity: float = 0.0  # of the vectors
    found_by: set = field(default_factory=set)
    queries: set = field(default_factory=set)
    via: str = ""


def retrieve(user, plan: Plan, scope: Scope, *, limit=20, with_connections=False) -> Result:
    started = time.monotonic()
    versions = dict(scope.apply(user).values_list("current_version", "pk"))  # version -> document
    result = Result(plan, [], len(versions))
    if versions:
        with_connections = with_connections or plan.intent == planner.CONNECTIONS
        found = _cached(user, plan, scope, versions, with_connections, result.notices)
        result.hits = _load(user, found, versions)[:limit]
    result.ms = int((time.monotonic() - started) * 1000)
    return result


def _cached(user, plan, scope, versions, with_connections, notices) -> list[dict]:
    """Repeated questions are answered from the cache. The key contains the user and the exact versions that
    may be read, and changes with the index, so a hit can't be out of date or show more than it should."""
    facts = [
        user.pk,
        services.index_epoch(),
        plan.intent,
        plan.queries,
        sorted(versions),
        sorted(scope.documents),
        with_connections,
    ]
    key = f"retrieval:{hashlib.sha256(json.dumps(facts).encode()).hexdigest()}"
    if (found := cache.get(key)) is None:
        found = _search(user, plan, scope, versions, with_connections, notices)
        if not notices:  # a reduced search is not worth keeping
            cache.set(key, found, CACHE_SECONDS)
    return found


# ---------------------------------------------------------------- finding


def _search(user, plan, scope, versions, with_connections, notices) -> list[dict]:
    collection = services.model_info().collection
    queries = plan.queries
    vectors = _embed(queries, notices)
    allowed = sorted(versions)
    groups = [allowed]
    if plan.intent == planner.COMPARE and 1 < len(versions) <= MAX_COMPARED and scope.documents:
        groups = [[version] for version in allowed]  # so that each document has its say

    candidates: dict[int, _Candidate] = defaultdict(_Candidate)
    meanings = _meanings(user, queries)
    searches, origins = [], []
    for number, query in enumerate(queries):
        for group in groups:
            if vectors:
                searches.append((qdrant.MEANING, vectors[number], group))
                origins.append(("meaning", number))
            if weights := query_weights(f"{query} {meanings}"):
                searches.append((qdrant.WORDS, weights, group))
                origins.append(("words", number))
    _collect(candidates, collection, searches, origins)
    best = sorted(candidates, key=lambda pk: -candidates[pk].score)
    if len(groups) > 1:  # the same share for each compared document
        owner = dict(Passage.objects.filter(pk__in=best).values_list("pk", "version_id"))
        share = CANDIDATES // len(groups)
        best = [pk for group in groups for pk in [p for p in best if owner.get(p) == group[0]][:share]]
    best = best[:CANDIDATES]
    if with_connections:
        best = _expand(user, plan, scope, versions, collection, vectors, candidates, best)
    return _judge(plan, candidates, best, versions, user, notices)


def _embed(queries, notices):
    try:
        return services.encoder().embed(queries, "query")
    except ServiceError:
        logger.warning("Searching by words only", exc_info=True)
        notices.append("Search by meaning is not available at the moment. Only exact words were searched.")
        return None


def _collect(candidates, collection, searches, origins):
    """Reciprocal rank fusion: what several searches rank high comes first. Scores of different searches
    can't be compared with each other, but ranks can."""
    if not searches:
        return
    for (source, number), ids in zip(
        origins, services.vectors().search(collection, searches, PER_SEARCH), strict=True
    ):
        for rank, (pk, score) in enumerate(ids):
            item = candidates[pk]
            if source != "words":
                item.similarity = max(item.similarity, score)
            item.score += 1 / (RRF + rank + 1)
            item.found_by.add(source)
            item.queries.add(number)


def _meanings(user, queries) -> str:
    """The full form of abbreviations in the question, as explained in documents the user can open."""
    words = {word.lower() for query in queries for word in re.findall(r"\b[A-Z][A-Za-z&.-]{1,9}\b", query)}
    if not words:
        return ""
    terms = connections.visible_entities(user).filter(kind=GraphEntity.Kind.TERM, key__in=words)
    return " ".join(terms.order_by("-document_count").values_list("meaning", flat=True)[:5])


def _expand(user, plan, scope, versions, collection, vectors, candidates, best) -> list[int]:
    """Graph retrieval: follows links from the best documents, and names from the question, and adds the
    passages there that fit the question."""
    owner = dict(Passage.objects.filter(pk__in=best[:10]).values_list("pk", "document_id"))
    seeds = list(dict.fromkeys(owner[pk] for pk in best[:10] if pk in owner))[:5]
    # A question about "HR/POL/2023/4" starts from that document, also when its text is a poor match.
    keys = [code_key(code) for query in plan.queries for code in find_codes(query)]
    named = DocumentIndex.objects.filter(
        reference_key__in=keys, document__in=visible_documents(user).values("pk")
    )
    seeds = list(dict.fromkeys([*named.values_list("document", flat=True), *seeds]))
    links = connections.neighbours(user, seeds)
    if scope != Scope():  # a chosen scope is a promise: connections must stay inside it
        inside = set(versions.values())
        links = [item for item in links if item[1] in inside and item[2].document_id in inside]
    titles = dict(visible_documents(user).filter(pk__in=seeds).values_list("pk", "title"))
    added: list[int] = []

    def add(pk, via):
        item = candidates[pk]
        item.found_by.add("connection")
        item.queries.add(0)
        item.via = item.via or via
        added.append(pk)

    # Names in the question, such as a project or a station, lead to every document that mentions them.
    words = f" {normalize_title(' '.join(plan.queries))} "
    parts = words.split()
    spans = {
        " ".join(parts[a:b]) for a in range(len(parts)) for b in range(a + 1, min(a + 7, len(parts)) + 1)
    }
    entities = connections.visible_entities(user).filter(key__in=spans).order_by("-document_count")[:5]
    for entity in entities:
        mentions = (
            Passage.objects.filter(entities=entity, version__in=versions)
            .order_by("document_id", "position")
            .distinct("document_id")
        )
        for pk in mentions.values_list("pk", flat=True)[:20]:
            add(pk, f"Mentions “{entity.label}”")

    # The sentence that makes the connection is the best source for it. Named documents are first in `seeds`.
    for _, _, link in sorted(links, key=lambda item: seeds.index(item[0])):
        add(link.passage_id, f"States the connection with “{link.target}”")

    linked = {other: (origin, link) for origin, other, link in reversed(links) if other not in seeds}
    if linked and vectors:
        targets = {
            version: pk
            for version, pk in visible_documents(user)
            .filter(pk__in=linked, current_version__isnull=False)
            .values_list("current_version", "pk")
        }
        extra: dict[int, _Candidate] = defaultdict(_Candidate)
        searches = [(qdrant.MEANING, vectors[0], [version]) for version in list(targets)[:8]]
        _collect(extra, collection, searches, [("connection", 0)] * len(searches))
        places = dict(Passage.objects.filter(pk__in=extra).values_list("pk", "document_id"))
        for pk in sorted(extra, key=lambda pk: -extra[pk].score):
            if pk in places:
                origin, link = linked[places[pk]]
                kind = link.get_kind_display().lower()
                candidates[pk].similarity = max(candidates[pk].similarity, extra[pk].similarity)
                add(pk, f"Connected with “{titles.get(origin, '')}” ({kind})")

    fresh = [pk for pk in dict.fromkeys(added) if pk not in best][:LINKED_PASSAGES]
    return [*best[: CANDIDATES - len(fresh)], *fresh]


# ---------------------------------------------------------------- judging


def _judge(plan, candidates, best, versions, user, notices) -> list[dict]:
    """Reads each passage together with the question, which is slower than comparing vectors but far more
    exact, and orders by the result."""
    rows = Passage.objects.in_bulk(best)
    best = [pk for pk in best if pk in rows]
    # A part of the question is judged by itself: a passage that answers one half is a good source.
    pairs, owners = [], []
    for pk in best:
        for number in {0, *candidates[pk].queries}:
            pairs.append((plan.queries[number], f"{rows[pk].context}\n{rows[pk].text}"))
            owners.append(pk)
    relevance: dict[int, float | None] = dict.fromkeys(best)
    try:
        for pk, score in zip(owners, services.encoder().rerank(pairs) if pairs else [], strict=True):
            relevance[pk] = max(score, relevance[pk] or 0)
    except ServiceError:
        logger.warning("Results are not reranked", exc_info=True)
        if not notices:
            notices.append("The results could not be checked for relevance, so their order is less exact.")
    else:
        named = _named_documents(plan, rows)
        old = connections.superseded_by(user, {rows[pk].document_id for pk in best})
        for pk in best:
            document = rows[pk].document_id
            if document not in named and (named or document in old):
                relevance[pk] *= LESS_LIKELY
        best.sort(key=lambda pk: -relevance[pk])
    return [
        {
            "pk": pk,
            "relevance": relevance[pk],
            "similarity": candidates[pk].similarity,
            "found_by": [
                name for name in ("meaning", "words", "connection") if name in candidates[pk].found_by
            ],
            "via": candidates[pk].via,
        }
        for pk in best
    ]


def _named_documents(plan, rows) -> set[int]:
    """Documents whose number is in the question. A reranking model can't tell similar numbers apart, but a
    person who types one means it. Questions about connections are about the other documents instead."""
    keys = {code_key(code) for query in plan.queries for code in find_codes(query)}
    if not keys or plan.intent == planner.CONNECTIONS:
        return set()
    documents = {row.document_id for row in rows.values()}
    indexes = DocumentIndex.objects.filter(reference_key__in=keys, document__in=documents)
    return set(indexes.values_list("document", flat=True))


def _load(user, found, versions) -> list[Hit]:
    """Turns ids into passages, and drops whatever the user can't open or is no longer in use."""
    allowed = Q(version__in=versions)
    if any("connection" in item["found_by"] for item in found):
        open_now = visible_documents(user).filter(current_version__isnull=False)
        allowed |= Q(version__in=open_now.values("current_version"))
    rows = {
        row.pk: row
        for row in Passage.objects.filter(allowed, pk__in=[item["pk"] for item in found]).select_related(
            "document__category", "version"
        )
    }
    old = connections.superseded_by(user, {row.document_id for row in rows.values()})
    titles = {
        item.pk: {"id": item.pk, "title": item.title, "reference": item.reference}
        for item in visible_documents(user).filter(pk__in=old.values())
    }
    return [
        Hit(
            passage=rows[item["pk"]],
            relevance=item["relevance"],
            similarity=item["similarity"],
            found_by=item["found_by"],
            via=item["via"],
            superseded_by=titles.get(old.get(rows[item["pk"]].document_id)),
        )
        for item in found
        if item["pk"] in rows
    ]
