"""Chooses what the model gets to read, within the space its context window has."""

import re
from dataclasses import dataclass

from django.conf import settings

from ai.retrieval import planner
from ai.retrieval.graph import find_codes
from ai.retrieval.passages import estimate_tokens
from ai.retrieval.prompts import Source
from apps.documents.access import visible_documents
from apps.retrieval.models import Passage
from apps.retrieval.search import Hit, Result, Scope

MAX_SOURCES = 8
OVERHEAD = 400  # instructions, source headings and the chat template
_about_the_past = re.compile(
    r"\b((19|20)\d\d|old|older|previous(ly)?|earlier|former(ly)?|before|was|were|did|used to|history|"
    r"superseded|replaced|changed?)\b",
    re.IGNORECASE,
)
PAGE_WORD = {"slide": "Slide", "sheet": "Sheet"}


@dataclass
class Space:
    """The token budget of one answer."""

    context: int
    output: int

    @classmethod
    def of(cls, model, parameters: dict) -> "Space":
        # A context length that an administrator has set for the model wins.
        context = parameters.get("num_ctx") or min(
            model.context_length or settings.ANSWER_CONTEXT_TOKENS, settings.ANSWER_CONTEXT_TOKENS
        )
        output = min(parameters.get("num_predict") or settings.ANSWER_MAX_TOKENS, context // 3)
        return cls(context, output)

    def for_input(self, *texts: str) -> int:
        """What is left after these texts. Token counts are estimates, so a tenth stays free."""
        used = sum(estimate_tokens(text) for text in texts)
        return max(0, int((self.context - self.output - OVERHEAD) * 0.9) - used)


def _pages(passage) -> str:
    if passage.page is None:
        return ""
    word = PAGE_WORD.get(passage.version.page_kind, "Page")
    if passage.page_end and passage.page_end != passage.page:
        return f"{word}s {passage.page}–{passage.page_end}"
    return f"{word} {passage.page}"


def _source(number: int, passage: Passage, text: str, hit: Hit | None = None) -> dict:
    """Stored with the answer, so that it still shows what the model saw after the document changes."""
    document = passage.document
    newer = hit.superseded_by if hit else None
    return {
        "number": number,
        "document": document.pk,
        "title": document.title,
        "reference": document.reference,
        "date": document.document_date.isoformat() if document.document_date else "",
        "version": passage.version.number,
        "section": " › ".join(passage.section),
        "page": passage.page,
        "pages": _pages(passage),
        "position": passage.first_block,
        "passage": passage.text,
        "text": text,
        "relevance": round(hit.relevance, 4) if hit and hit.relevance is not None else None,
        "via": hit.via if hit else "",
        "superseded_by": newer,
    }


def as_prompt(source: dict) -> Source:
    newer = source["superseded_by"]
    return Source(
        number=source["number"],
        title=source["title"],
        reference=source["reference"],
        section=source["section"],
        page=source["pages"],
        date=source["date"],
        note=f"OUT OF DATE. Superseded by: {newer['title']} {newer['reference']}".strip() if newer else "",
        text=source["text"],
    )


def _without_replaced(result: Result, hits: list[Hit]) -> list[Hit]:
    """Leaves out a replaced document when its successor answers the question at least as well, because
    small models quote the old figure in spite of its mark. Questions about the past keep it."""
    question = result.plan.queries[0]
    if result.plan.intent != planner.LOOKUP or _about_the_past.search(question) or find_codes(question):
        return hits
    best: dict[int, float] = {}
    for hit in hits:
        pk = hit.passage.document_id
        best[pk] = max(best.get(pk, 0), hit.relevance or 0)
    kept = [
        hit
        for hit in hits
        if not hit.superseded_by or best.get(hit.superseded_by["id"], -1) < best[hit.passage.document_id]
    ]
    if len(kept) < len(hits):
        result.notices.append(
            "An older document was left out, because a newer one that replaces it answers this."
        )
    return kept


def sources_from(result: Result, budget: int) -> list[dict]:
    """The best passages, each widened to the part of the document around it while there is room."""
    hits = result.relevant()
    if result.plan.intent == planner.COMPARE:
        hits = _take_turns(result.hits if len({hit.passage.document_id for hit in hits}) < 2 else hits)
    hits = _without_replaced(result, hits)[: MAX_SOURCES * 3]
    keys = {(hit.passage.version_id, hit.passage.group) for hit in hits}
    groups: dict[tuple, list[Passage]] = {key: [] for key in keys}
    for row in Passage.objects.filter(
        version__in={version for version, _ in keys}, group__in={group for _, group in keys}
    ):
        if (row.version_id, row.group) in groups:
            groups[row.version_id, row.group].append(row)
    sources, seen = [], set()
    for hit in hits:
        passage = hit.passage
        key = (passage.version_id, passage.group)
        if key in seen or passage.pk in seen or len(sources) == MAX_SOURCES:
            continue
        whole = "\n".join(row.text for row in groups[key])
        # Leave room for other sources: one long section must not push out all the rest.
        if estimate_tokens(whole) <= max(budget // 2, 1) and len(groups[key]) > 1:
            text = whole
            seen.add(key)
        else:
            text = passage.text
            seen.add(passage.pk)
        cost = estimate_tokens(text) + 40
        if cost > budget:
            if sources:
                continue
            text = text[: max(200, budget * 3)]  # a tiny context window still gets one source
        budget -= cost
        sources.append(_source(len(sources) + 1, passage, text, hit))
    return sources


def _take_turns(hits: list[Hit]) -> list[Hit]:
    """Orders hits so that the documents alternate."""
    queues: dict[int, list[Hit]] = {}
    for hit in hits:
        queues.setdefault(hit.passage.document_id, []).append(hit)
    result = []
    while any(queues.values()):
        result += [queue.pop(0) for queue in queues.values() if queue]
    return result


def sources_for_summary(user, scope: Scope, budget: int) -> tuple[list[dict], str]:
    """The chosen documents from start to end. When they don't fit, parts at even distances are read, and
    the second value says so."""
    documents = scope.apply(user).values("current_version")
    rows = list(
        Passage.objects.filter(version__in=documents, document__in=visible_documents(user).values("pk"))
        .select_related("document", "version")
        .order_by("document_id", "position")
    )
    parts: list[list[Passage]] = []
    for row in rows:
        if parts and (parts[-1][0].version_id, parts[-1][0].group) == (row.version_id, row.group):
            parts[-1].append(row)
        else:
            parts.append([row])
    size = lambda part: sum(row.tokens for row in part) + 40  # noqa: E731
    total, chosen = sum(size(part) for part in parts), parts
    if total > budget and parts:
        count = max(1, int(len(parts) * budget / total))
        step = len(parts) / count
        chosen = [parts[int(index * step)] for index in range(count)]
    sources = []
    for part in chosen:
        if size(part) > budget and sources:
            continue
        budget -= size(part)
        text = "\n".join(row.text for row in part)
        if budget < 0:
            text = text[: max(200, (budget + size(part)) * 3)]
        sources.append(_source(len(sources) + 1, part[0], text))
    notice = ""
    if len(sources) < len(parts):
        notice = (
            f"The model can't read this much text at once. {len(sources)} of {len(parts)} parts were used."
        )
    return sources, notice
