"""Reads the documents of a profile and writes what they have in common into a draft."""

import logging
from statistics import mean

from django.db import transaction
from django.utils import timezone

from ai.style.check import check_style
from ai.style.derive import Sample, derive
from ai.style.measure import measure
from ai.style.rules import CUSTOM
from ai.style.text import parts_from_blocks
from apps.audit.service import record
from apps.monitoring.events import publish

from . import service
from .models import StyleProfile, StyleRule, StyleVersion

logger = logging.getLogger(__name__)
Analysis = StyleProfile.Analysis
MAX_DOCUMENTS = 100  # the newest ones; more hardly change the result
MAX_BLOCKS = 4000  # of each document
MAX_EXAMPLES = 3
FEW = 3
DIFFERENT = 60  # percent of the rules; a document below it has another style


def announce(profile):
    data = {"id": profile.pk, "analysis": profile.analysis, "analysis_progress": profile.analysis_progress}
    publish("styles.manage", "style_profile", data)


def _report(profile, progress) -> bool:
    """False when the profile was deleted, or another run has taken over."""
    profile.analysis_progress, before = progress, profile.analysis_at
    profile.analysis_at = timezone.now()
    alive = StyleProfile.objects.filter(pk=profile.pk, analysis=Analysis.RUNNING, analysis_at=before).update(
        analysis_progress=progress, analysis_at=profile.analysis_at
    )
    announce(profile)
    return bool(alive)


def run(profile_id: int):
    now = timezone.now()
    claimed = StyleProfile.objects.filter(pk=profile_id, analysis=Analysis.QUEUED).update(
        analysis=Analysis.RUNNING, analysis_at=now
    )
    if not claimed:
        return
    profile = StyleProfile.objects.select_related("analysis_by").get(pk=profile_id)
    announce(profile)
    try:
        _analyze(profile)
    except Exception:
        logger.exception("Analysis of style profile %s failed", profile_id)
        StyleProfile.objects.filter(pk=profile_id, analysis=Analysis.RUNNING).update(
            analysis=Analysis.FAILED,
            analysis_error="The analysis failed unexpectedly. The index worker's log has the details.",
        )
        profile.analysis = Analysis.FAILED
        announce(profile)


def _analyze(profile):
    user = profile.analysis_by
    suitable = service.suitable_documents(user).filter(style_profiles=profile)
    documents = list(
        suitable.select_related("current_version").order_by("-document_date", "-created_at")[:MAX_DOCUMENTS]
    )
    samples, texts = [], []
    for number, document in enumerate(documents):
        version = document.current_version
        parts = parts_from_blocks(version.blocks.order_by("position")[:MAX_BLOCKS])
        samples.append(Sample(measure(parts), version.headers, version.footers))
        texts.append(parts)
        if not _report(profile, 5 + 75 * (number + 1) // len(documents)):
            return
    full = [number for number, sample in enumerate(samples) if sample.measurement.words]
    samples, texts = [samples[n] for n in full], [texts[n] for n in full]
    documents = [documents[n] for n in full]
    found = derive(samples)
    if not _report(profile, 90):
        return

    pairs = [(rule.kind, rule.value) for rule in found]
    sources = []
    for document, sample, parts in zip(documents, samples, texts, strict=True):
        score = check_style(parts, pairs, measured=sample.measurement).score
        sources.append({"document": document.pk, "version": document.current_version.number, "score": score})
    notices = _notices(len(documents), suitable.count(), found, sources)

    def example(item) -> dict:
        document = documents[item.document]
        place = {"document": document.pk, "version": document.current_version.number}
        return place | {"position": item.position, "text": item.text}

    rows = [
        StyleRule(
            kind=rule.kind,
            value=rule.value,
            support=rule.support,
            measured=rule.measured,
            examples=[example(item) for item in rule.examples[:MAX_EXAMPLES]],
        )
        for rule in found
    ]
    version = _store(profile, rows, sources, _figures(samples), notices)
    if version:
        record(None, "style.analyzed", profile, actor=user, documents=len(documents), rules=len(rows))


def _notices(read, available, found, sources) -> list[str]:
    notices = []
    if read < available:
        notices.append(f"The newest {read} of {available} documents were read.")
    if read < FEW:
        notices.append("With fewer than three documents, a rule can be the habit of one author.")
    different = sum(1 for item in sources if item["score"] is not None and item["score"] < DIFFERENT)
    if different and read >= FEW:
        these = "document follows" if different == 1 else "documents follow"
        notices.append(
            f"{different} {these} less than {DIFFERENT}% of these rules and may belong to another style."
        )
    if not found:
        notices.append("These documents have too little in common for a rule.")
    return notices


def _figures(samples) -> dict:
    """Averages over the documents."""
    values = {"documents": len(samples)}
    for name in ("length", "sentence_length", "paragraph_length"):
        known = [s.measurement.values[name] for s in samples if name in s.measurement.values]
        if known:
            values[name] = round(mean(known), 1)
    for name in ("passive", "we", "i"):
        known = [s.measurement.figures[name] for s in samples if name in s.measurement.figures]
        if known:
            values[name] = round(100 * mean(known))
    return values


@transaction.atomic
def _store(profile, rows, sources, figures, notices) -> StyleVersion | None:
    """Writes the rules into the draft. What a person has decided since stays: own rules, changed values,
    and rules that were turned off."""
    locked = (
        StyleProfile.objects.select_for_update()
        .filter(pk=profile.pk, analysis=Analysis.RUNNING, analysis_at=profile.analysis_at)
        .first()
    )
    if locked is None:
        return None
    draft = service.draft_of(locked)
    before = draft or locked.approved_version
    decided = list(before.rules.all()) if before else []
    draft = draft or service.new_draft(locked, profile.analysis_by)
    draft.sources, draft.figures, draft.notices = sources, figures, notices
    draft.save()
    own = [rule for rule in decided if rule.origin == StyleRule.Origin.PERSON]
    off = {rule.kind for rule in decided if not rule.is_enabled}
    taken = {rule.kind for rule in own if rule.kind != CUSTOM}
    draft.rules.all().delete()
    kept = [
        StyleRule(kind=rule.kind, value=rule.value, origin=rule.origin, is_enabled=rule.is_enabled)
        for rule in own
    ]
    for rule in rows:
        rule.is_enabled = rule.kind not in off
    rows = [rule for rule in rows if rule.kind not in taken] + kept
    for rule in rows:
        rule.version = draft
    StyleRule.objects.bulk_create(rows)
    locked.analysis, locked.analysis_progress = Analysis.IDLE, 100
    locked.save()
    transaction.on_commit(lambda: announce(locked))
    return draft
