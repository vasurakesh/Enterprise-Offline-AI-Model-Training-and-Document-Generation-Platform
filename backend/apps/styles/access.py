"""Who may use and change styles and terms.

An approved profile serves everybody in its department, or in the organization. Drafts are only for those
who manage them. The documents behind a profile keep their own access: examples from them are shown only to
people who can open them.
"""

from django.db.models import Q

from apps.documents.access import MANAGE_ALL

from .models import StyleProfile, Term


def _audience(user) -> Q:
    return Q(department=None) | (Q(department_id=user.department_id) if user.department_id else Q())


def manages(user, department_id) -> bool:
    if user.can(MANAGE_ALL):
        return user.can("styles.manage")
    return user.can("styles.manage") and department_id is not None and department_id == user.department_id


def manages_any(user) -> bool:
    return user.can("styles.manage") and (user.can(MANAGE_ALL) or user.department_id is not None)


def managed(user, queryset):
    """Those of a queryset of profiles or terms that the user may change."""
    if not manages_any(user):
        return queryset.none()
    return queryset if user.can(MANAGE_ALL) else queryset.filter(department_id=user.department_id)


def usable_profiles(user):
    """What the user can write with."""
    if not user.can("styles.view"):
        return StyleProfile.objects.none()
    rows = StyleProfile.objects.filter(approved_version__isnull=False)
    return rows if user.can(MANAGE_ALL) else rows.filter(_audience(user))


def visible_profiles(user):
    if not user.can("styles.view"):
        return StyleProfile.objects.none()
    own = managed(user, StyleProfile.objects.all())
    return StyleProfile.objects.filter(Q(pk__in=usable_profiles(user)) | Q(pk__in=own))


def visible_terms(user):
    """Approved terms, and for managers also the rejected suggestions of their area."""
    if not user.can("styles.view"):
        return Term.objects.none()
    approved = Term.objects.filter(status=Term.Status.APPROVED)
    if not user.can(MANAGE_ALL):
        approved = approved.filter(_audience(user))
    return Term.objects.filter(Q(pk__in=approved) | Q(pk__in=managed(user, Term.objects.all())))


def terms_for(user, department_id=None) -> list[Term]:
    """The terms that hold for the user's texts. A department's own decision goes before the general one."""
    own = department_id or user.department_id
    rows = Term.objects.filter(
        Q(department=None) | Q(department_id=own) if own else Q(department=None),
        status=Term.Status.APPROVED,
    )
    chosen = {}
    for row in sorted(rows, key=lambda row: row.department_id is not None):
        chosen[row.key] = row
    return sorted(chosen.values(), key=lambda row: row.term.lower())
