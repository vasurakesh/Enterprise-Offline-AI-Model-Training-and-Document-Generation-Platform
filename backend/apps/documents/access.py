"""Who may see and change what. This is the only place that decides it.

Everything that reads documents starts from `visible_documents`. Retrieval has to do the same, so that
an answer can never quote a document its reader could not open.
"""

from django.db.models import Q

from .models import Document, KnowledgeBase, Visibility

MANAGE_ALL = "documents.manage_all"


def _shared_with(user) -> Q:
    allowed = Q(visibility=Visibility.ORGANIZATION)
    if user.department_id:
        allowed |= Q(visibility=Visibility.DEPARTMENT, department_id=user.department_id)
        # A subquery instead of a join, so that rows are not repeated.
        shared = Document.shared_departments.through.objects.filter(department_id=user.department_id)
        allowed |= Q(visibility=Visibility.DEPARTMENT, pk__in=shared.values("document_id"))
    return allowed


def visible_documents(user):
    if user.can(MANAGE_ALL):
        return Document.objects.all()
    if not user.can("documents.view"):
        return Document.objects.none()
    return Document.objects.filter(_shared_with(user) | Q(visibility=Visibility.PRIVATE, owner_id=user.pk))


def visible_knowledge_bases(user):
    if user.can(MANAGE_ALL):
        return KnowledgeBase.objects.all()
    if not user.can("knowledge.view"):
        return KnowledgeBase.objects.none()
    allowed = Q(visibility=Visibility.ORGANIZATION)
    if user.department_id:
        shared = KnowledgeBase.shared_departments.through.objects.filter(department_id=user.department_id)
        allowed |= Q(department_id=user.department_id) | Q(pk__in=shared.values("knowledgebase_id"))
    return KnowledgeBase.objects.filter(allowed)


def _manages(user, code, department_id) -> bool:
    return user.can(MANAGE_ALL) or (
        user.can(code) and department_id is not None and department_id == user.department_id
    )


def can_edit_document(user, document) -> bool:
    """For a document the user can already see."""
    if document.visibility == Visibility.PRIVATE:
        return document.owner_id == user.pk or user.can(MANAGE_ALL)
    if _manages(user, "documents.manage", document.department_id):
        return True
    # Owners keep control of what they share with their department, but not of what the whole
    # organization relies on.
    return (
        document.owner_id == user.pk
        and document.visibility == Visibility.DEPARTMENT
        and document.department_id == user.department_id
    )


def can_edit_knowledge_base(user, base) -> bool:
    return _manages(user, "knowledge.manage", base.department_id)


def placement_error(user, code, visibility, department, shared) -> str | None:
    """Why the user may not put something there, or None. `code` is the department-level capability."""
    if visibility == Visibility.DEPARTMENT and department is None:
        return "Choose a department."
    if shared and visibility != Visibility.DEPARTMENT:
        return "Only department documents can be shared with other departments."
    if user.can(MANAGE_ALL):
        return None
    if department is not None and department.pk != user.department_id:
        return "You can only use your own department."
    if user.can(code) and department is not None:
        return None
    if visibility == Visibility.ORGANIZATION or shared:
        return "Only administrators can share with other departments or the whole organization."
    return None
