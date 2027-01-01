"""Changes to profiles, their versions and rules. Used by the views and the analysis."""

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from ai.style import rules as catalogue
from apps.documents.access import visible_documents
from apps.documents.models import Visibility

from .models import StyleProfile, StyleProfileDocument, StyleRule, StyleVersion

Analysis = StyleProfile.Analysis
Status = StyleVersion.Status
BUSY = (Analysis.QUEUED, Analysis.RUNNING)


class StyleError(Exception):
    """The operation is not possible. The message is for the user."""


def suitable_documents(user):
    """Documents that can show a style: read, open to the user, and shared with others. A style is for
    everybody, so what it says must not come from someone's private document."""
    return (
        visible_documents(user).filter(current_version__isnull=False).exclude(visibility=Visibility.PRIVATE)
    )


def add_documents(profile, user, documents) -> int:
    """Adds those of the queryset that are suitable. Returns how many are new."""
    chosen = suitable_documents(user).filter(pk__in=documents.values("pk")).exclude(style_profiles=profile)
    rows = [StyleProfileDocument(profile=profile, document=document, added_by=user) for document in chosen]
    return len(StyleProfileDocument.objects.bulk_create(rows, ignore_conflicts=True))


def _lock(profile) -> StyleProfile:
    return StyleProfile.objects.select_for_update().get(pk=profile.pk)


@transaction.atomic
def request_analysis(profile, user):
    from .tasks import analyze

    profile = _lock(profile)
    if profile.analysis in BUSY:
        raise StyleError("The documents are already being analyzed.")
    if not suitable_documents(user).filter(style_profiles=profile).exists():
        raise StyleError("Add documents first. They must have been read, and be shared with others.")
    profile.analysis, profile.analysis_error, profile.analysis_progress = Analysis.QUEUED, "", 0
    profile.analysis_by, profile.analysis_at = user, timezone.now()
    profile.save()
    transaction.on_commit(lambda: analyze.delay(profile.pk))


# ---------------------------------------------------------------- versions


def draft_of(profile) -> StyleVersion | None:
    return profile.versions.filter(status=Status.DRAFT).first()


def new_draft(profile, user, **fields) -> StyleVersion:
    number = (profile.versions.aggregate(Max("number"))["number__max"] or 0) + 1
    return StyleVersion.objects.create(profile=profile, number=number, created_by=user, **fields)


@transaction.atomic
def start_draft(profile, user) -> StyleVersion:
    """A draft to edit: the open one, or a copy of the approved version, or an empty one."""
    profile = _lock(profile)
    if draft := draft_of(profile):
        return draft
    source = profile.approved_version
    if source is None:
        return new_draft(profile, user)
    draft = new_draft(profile, user, sources=source.sources, figures=source.figures, notices=source.notices)
    for rule in source.rules.all():
        rule.pk, rule._state.adding, rule.version = None, True, draft
        rule.save()
    return draft


@transaction.atomic
def approve(version, user, note="") -> StyleVersion:
    """Makes a draft, or an earlier version, the one that people write with."""
    profile = _lock(version.profile)
    version = StyleVersion.objects.select_for_update().get(pk=version.pk)
    if version.status == Status.APPROVED:
        raise StyleError("This version is already in use.")
    if not version.rules.filter(is_enabled=True).exists():
        raise StyleError("This version has no rule that is turned on.")
    profile.versions.filter(status=Status.APPROVED).update(status=Status.RETIRED)
    version.status, version.approved_by, version.approved_at = Status.APPROVED, user, timezone.now()
    if note:
        version.note = note
    version.save()
    profile.approved_version = version
    profile.save(update_fields=["approved_version", "updated_at"])
    return version


@transaction.atomic
def discard(version):
    version = StyleVersion.objects.select_for_update().get(pk=version.pk)
    if version.status != Status.DRAFT:
        raise StyleError("Only a draft can be discarded.")
    version.delete()


# ---------------------------------------------------------------- rules


def _open_version(version) -> StyleVersion:
    version = StyleVersion.objects.select_for_update().get(pk=version.pk)
    if version.status != Status.DRAFT:
        raise StyleError("An approved version can't be changed. Start a new draft.")
    return version


def _value(kind, value):
    try:
        return catalogue.clean_value(kind, value)
    except ValueError as exc:
        raise StyleError(str(exc)) from exc


@transaction.atomic
def add_rule(version, kind, value) -> StyleRule:
    version = _open_version(version)
    value = _value(kind, value)
    if kind != catalogue.CUSTOM and version.rules.filter(kind=kind).exists():
        raise StyleError("This version already has a rule of this kind. Change that one.")
    return StyleRule.objects.create(version=version, kind=kind, value=value, origin=StyleRule.Origin.PERSON)


@transaction.atomic
def change_rule(rule, *, value=None, is_enabled=None) -> StyleRule:
    _open_version(rule.version)
    rule = StyleRule.objects.select_for_update().get(pk=rule.pk)
    if value is not None and (value := _value(rule.kind, value)) != rule.value:
        rule.value, rule.origin = value, StyleRule.Origin.PERSON
        rule.support = rule.measured = 0  # the counts were for the old value
        rule.examples = []
    if is_enabled is not None:
        rule.is_enabled = is_enabled
    rule.save()
    return rule


@transaction.atomic
def delete_rule(rule):
    _open_version(rule.version)
    rule.delete()
