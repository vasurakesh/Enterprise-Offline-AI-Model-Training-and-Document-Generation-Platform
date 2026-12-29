import ipaddress

from .models import AuditLog


def client_ip(request) -> str | None:
    """The caller's address. Nginx overwrites X-Real-IP, so a client can't choose its value."""
    raw = request.META.get("HTTP_X_REAL_IP") or request.META.get("REMOTE_ADDR")
    try:
        return str(ipaddress.ip_address(raw))
    except ValueError:
        return None


def record(request, action, target=None, *, actor=None, label=None, **metadata) -> AuditLog:
    """Writes one entry. `request` is None for work done by a background task."""
    if actor is None and request is not None and request.user.is_authenticated:
        actor = request.user
    return AuditLog.objects.create(
        actor=actor,
        action=action,
        target_type=target._meta.model_name if target else "",
        target_id=str(target.pk) if target else "",
        target_label=(label or (str(target) if target else ""))[:200],
        ip_address=client_ip(request) if request is not None else None,
        metadata=metadata,
    )
