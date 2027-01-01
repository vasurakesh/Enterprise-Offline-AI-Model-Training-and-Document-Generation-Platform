"""Writes and checks text in a style, as a stream of events.

The order of work: find the style, note what the text does not follow yet, let the model write, and then
check the result: against the rules, against the approved terms, and against the facts of the original. The
model is trusted with the wording only.
"""

import asyncio
import json
import logging
from dataclasses import asdict
from typing import Literal

from asgiref.sync import sync_to_async
from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ai.documents.classify import classify
from ai.retrieval.keywords import terms as stems
from ai.retrieval.passages import estimate_tokens
from ai.style import prompts
from ai.style.check import FAILED, check_style
from ai.style.facts import compare_facts, lost_sentences
from ai.style.rules import sentence
from ai.style.terms import Term as StyleTerm
from ai.style.terms import relevant_terms
from ai.style.text import parts_from_text, words
from apps.chat.answering import choose_model
from apps.documents.access import visible_documents
from apps.documents.models import DocumentCategory
from apps.model_registry.registry import current_version
from apps.model_registry.streaming import as_line, model_client, problems, run_model, stream

from .access import terms_for, usable_profiles
from .models import StyleProfile

logger = logging.getLogger(__name__)
MAX_TEXT = 60_000
TEMPERATURE = 0.2
MARGIN = 200  # tokens for the chat template and the rest of the instructions
EXAMPLE_TOKENS = 450
NO_STYLE = "No approved writing style fits this clearly. Choose one."


class StyleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    # Without a profile, the kind of document decides.
    profile: int | None = None
    # A complete document, or a part of one that needs no salutation and no sections.
    whole: bool = True
    # The facts to compare with, when `text` itself is already a result.
    original: str | None = Field(None, max_length=MAX_TEXT)

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value):
        value = value.replace("\0", "").strip()
        if not value:
            raise ValueError("Write something first.")
        return value


class WriteRequest(StyleRequest):
    # "rewrite" changes the wording of `text`. "draft" follows `text` as an instruction.
    mode: Literal["rewrite", "draft"] = "rewrite"
    # For a rewrite: what else to do, such as "make it shorter".
    wish: str = Field("", max_length=2000)
    model: int | None = None


# ---------------------------------------------------------------- the style


def choose_profile(user, text: str, profile_id: int | None, *, instruction=False):
    """The profile, and why it was chosen. (None, "") when nothing fits."""
    profiles = usable_profiles(user).select_related("category", "approved_version", "department")
    if profile_id:
        return profiles.filter(pk=profile_id).first(), "Your choice"
    usable = [profile for profile in profiles if profile.category]
    # A department's own style goes before the general one.
    usable.sort(key=lambda profile: (profile.department_id != user.department_id, profile.pk))
    by_category: dict[int, StyleProfile] = {}
    for profile in usable:
        by_category.setdefault(profile.category_id, profile)
    if instruction:
        # "Prepare a letter to …" names the kind. The one that is named first is meant.
        said = stems(text[:500])
        named = []
        for category_id, profile in by_category.items():
            name = stems(profile.category.name)
            last = name[-1:]  # "letter" for "official letter"
            if name and all(word in said for word in name):
                named.append((0, said.index(name[0]), category_id))
            elif last and last[0] in said:
                named.append((1, said.index(last[0]), category_id))
        if named:
            profile = by_category[min(named)[2]]
            return profile, f"Your instruction asks for this: {profile.category.name}"
    # Every category takes part, so that a text of a kind without a style is not forced into another one.
    categories = {str(row.pk): row for row in DocumentCategory.objects.all()}
    found = classify(parts_from_text(text), "", [(key, row.phrases) for key, row in categories.items()])
    if found and int(found.category) in by_category:
        profile = by_category[int(found.category)]
        return profile, f"The text looks like this: {profile.category.name}"
    return None, ""


class Style:
    """A profile made ready for writing and checking."""

    def __init__(self, user, profile: StyleProfile, reason: str):
        self.user, self.profile, self.reason = user, profile, reason
        self.version = profile.approved_version
        self.rules = list(self.version.rules.filter(is_enabled=True))
        self.pairs = [(rule.kind, rule.value) for rule in self.rules]
        self.terms = [
            StyleTerm(row.term, row.abbreviation, tuple(row.avoid))
            for row in terms_for(user, profile.department_id)
        ]

    def card(self) -> dict:
        return {
            "id": self.profile.pk,
            "name": self.profile.name,
            "version": self.version.number,
            "reason": self.reason,
        }

    def check(self, text: str, whole: bool):
        return check_style(parts_from_text(text), self.pairs, self.terms, whole=whole)

    def report(self, text: str, whole: bool, original: str | None = None) -> dict:
        check = self.check(text, whole)
        findings = [
            {
                "rule": self.rules[item.index].pk,
                "kind": item.kind,
                "text": self.rules[item.index].text,
                "status": item.status,
                "detail": item.detail,
            }
            for item in check.findings
        ]
        facts = None
        if original is not None:
            allowed = "\n".join(rule.text for rule in self.rules)
            facts = compare_facts(original, parts_from_text(text), raw=text, allowed=allowed).as_dict()
        return {
            "profile": self.card(),
            "score": check.score,
            "findings": findings,
            "terms": [asdict(item) for item in check.terms],
            "facts": facts,
            "words": check.words,
            "sentences": check.sentences,
        }

    def problems(self, text: str, whole: bool) -> list[str]:
        """What a text does not follow yet, for the instructions to the model."""
        check = self.check(text, whole)
        found = [
            sentence(kind, value, prompts.LIST_LIMIT)
            for kind, value in (self.pairs[item.index] for item in check.findings if item.status == FAILED)
        ]
        return found + [f"Write “{item.use}” instead of “{item.found}”." for item in check.terms]

    def lacks_structure(self, text: str) -> bool:
        """Whether parts or sections are missing. Then an example helps more than a list of rules."""
        check = self.check(text, True)
        return any(item.status == FAILED and item.kind in ("parts", "sections") for item in check.findings)

    def example(self, budget: int) -> str:
        """The start of a typical document that the user can open."""
        scores = {item["document"]: item["score"] or 0 for item in self.version.sources}
        documents = (
            visible_documents(self.user)
            .filter(pk__in=scores, style_profiles=self.profile, current_version__isnull=False)
            .select_related("current_version")
        )
        best = sorted(documents, key=lambda d: (-scores[d.pk], d.current_version.word_count, d.pk))
        if not best:
            return ""
        lines, used = [], 0
        for block in best[0].current_version.blocks.exclude(kind__in=["image", "note"])[:60]:
            text = f"{'# ' if block.kind == 'heading' else ''}{block.marker} {block.text}".strip()
            used += estimate_tokens(text)
            if used > budget:
                break
            lines.append(text)
        return "\n\n".join(lines)


# ---------------------------------------------------------------- writing


class Job:
    """One request with everything that is needed to carry it out."""

    def __init__(self, user, body: WriteRequest, model, style: Style):
        self.user, self.body, self.model, self.style = user, body, model, style
        version = current_version(model)
        self.base = version.system_prompt if version else ""
        self.parameters = version.parameters if version else {}
        self.context = self.parameters.get("num_ctx") or min(
            model.context_length or settings.ANSWER_CONTEXT_TOKENS, settings.ANSWER_CONTEXT_TOKENS
        )
        self.notices: list[str] = []

    def _system(self, task: str, text: str, *, first=True, last=True, example=False) -> str:
        style = self.style
        terms = relevant_terms(text, style.terms)
        rules = prompts.brief(style.pairs, terms, whole=self.body.whole, first=first, last=last)
        found = style.example(min(EXAMPLE_TOKENS, self.context // 8)) if example else ""
        return prompts.system_message(task, rules, [found] if found else [], self.base)

    def steps(self) -> list[tuple[list[dict], dict]]:
        """The calls to the model: messages and options. A long text is rewritten in pieces."""
        body, text = self.body, self.body.text
        if body.mode == "draft":
            system = self._system(prompts.DRAFT, text, example=body.whole)
            return [self._call(system, prompts.draft_message(text), self.context)]
        # The result needs about as much room as the text, and formal language is longer.
        fixed = (
            estimate_tokens(self._system(prompts.REWRITE, text, example=body.whole))
            + estimate_tokens(body.wish)
            + 2 * MARGIN
        )
        room = max(200, int((self.context - fixed) / 2.8))
        pieces = prompts.split_text(text, room)
        if len(pieces) == 1 and body.whole and self.style.lacks_structure(text):
            system = self._system(prompts.DOCUMENT, text, example=True)
            limit = int(estimate_tokens(text) * 1.8) + 1000
            return [self._call(system, prompts.document_message(text, body.wish), limit)]
        # In a second round, what the first one lost. Nobody knows which part of a long text it belongs to.
        lost = lost_sentences(body.original, text) if body.original and len(pieces) == 1 else []
        calls = []
        for number, piece in enumerate(pieces, 1):
            # A small model drops the head of a letter unless it sees one.
            edges = {"first": number == 1, "last": number == len(pieces)}
            system = self._system(prompts.REWRITE, piece, example=body.whole and len(pieces) == 1, **edges)
            failed = self.style.problems(piece, body.whole and len(pieces) == 1)
            asked = prompts.rewrite_message(
                piece, failed, part=number, parts=len(pieces), wish=body.wish, lost=lost
            )
            calls.append(self._call(system, asked, int(estimate_tokens(piece) * 1.8) + 400))
        return calls

    def _call(self, system: str, asked: str, limit: int) -> tuple[list[dict], dict]:
        used = estimate_tokens(system) + estimate_tokens(asked) + MARGIN
        output = max(200, min(limit, self.context - used))
        size = {"num_ctx": self.context, "num_predict": output}
        messages = [{"role": "system", "content": system}, {"role": "user", "content": asked}]
        return messages, {"temperature": TEMPERATURE} | self.parameters | size


def _prepare(user, body: WriteRequest):
    if user.must_change_password or not (user.can("models.use") and user.can("styles.view")):
        return JsonResponse({"detail": "You can't write with a style."}, status=403)
    profile, reason = choose_profile(user, body.text, body.profile, instruction=body.mode == "draft")
    if profile is None:
        detail = "This writing style is not available." if body.profile else NO_STYLE
        return JsonResponse({"detail": detail}, status=404 if body.profile else 409)
    model = choose_model(user, body.model)
    if model is None:
        detail = (
            "This model is not available."
            if body.model
            else "An administrator has to choose a default model first."
        )
        return JsonResponse({"detail": detail}, status=409)
    job = Job(user, body, model, Style(user, profile, reason))
    return job, job.steps()


async def _write(job: Job, steps):
    body, pieces = job.body, []
    try:
        yield {"type": "profile", "profile": job.style.card(), "model": job.model.name}
        for number, (messages, options) in enumerate(steps, 1):
            if len(steps) > 1:
                yield {"type": "step", "text": f"Writing part {number} of {len(steps)}"}
            if pieces:
                yield {"type": "token", "text": "\n\n"}
            text, cut = "", False
            async for event in run_model(model_client(), job.model, job.user, messages, options):
                if event["type"] == "error":
                    yield event
                    return
                if event["type"] == "token":
                    text += event["text"]
                elif event["type"] == "done":
                    cut = event["output_tokens"] >= options["num_predict"]
                    continue
                yield event
            text = prompts.without_wrapping(text)
            if not words(text):
                detail = "The model returned no usable text. Try again, or choose a larger model."
                yield {"type": "error", "detail": detail}
                return
            pieces.append(text)
            if cut:
                notice = "The model reached its length limit, so the end of the text may be missing."
                job.notices = [notice]
        text = "\n\n".join(pieces)
        report = await sync_to_async(job.style.report)(text, body.whole, body.original or body.text)
        before = None
        if body.mode == "rewrite":
            before = (await sync_to_async(job.style.check)(body.text, body.whole)).score
        yield {"type": "final", "text": text, "report": report, "before": before, "notices": job.notices}
    except (asyncio.CancelledError, GeneratorExit):
        raise
    except Exception:
        logger.exception("Writing in style %s failed", job.style.profile.pk)
        yield {"type": "error", "detail": "The text could not be finished. The log has the details."}


async def _lines(job, steps):
    async for event in _write(job, steps):
        yield as_line(event)


@require_POST
async def write(request):
    user = await request.auser()
    if not user.is_authenticated:
        return JsonResponse({"detail": "Sign in first."}, status=401)
    try:
        body = WriteRequest.model_validate(json.loads(request.body))
    except ValidationError as exc:
        return problems(exc)
    except ValueError:
        return JsonResponse({"detail": "The request is not valid JSON."}, status=400)
    prepared = await sync_to_async(_prepare)(user, body)
    if isinstance(prepared, JsonResponse):
        return prepared
    return stream(_lines(*prepared))
