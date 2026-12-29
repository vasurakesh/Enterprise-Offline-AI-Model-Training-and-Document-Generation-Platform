from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission


class SignedIn(BasePermission):
    """Any signed-in user, including one who still has to replace a temporary password."""

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)


class HasCapability(BasePermission):
    """Checks the capability the view declares, and denies by default.

    A view sets `capability = "models.view"`, or `capabilities = {"list": ..., "destroy": ...}`
    keyed by action or HTTP method. A view that declares nothing is closed to everyone.
    """

    code: str | None = None

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if user.must_change_password:
            raise PermissionDenied("Change your temporary password first.", "password_change_required")
        code = self.code
        if code is None:
            table = getattr(view, "capabilities", {})
            action = getattr(view, "action", None)
            code = table.get(action) or table.get(request.method) or getattr(view, "capability", None)
        return bool(code) and user.can(code)


def capability(code: str):
    return type("Requires", (HasCapability,), {"code": code})
