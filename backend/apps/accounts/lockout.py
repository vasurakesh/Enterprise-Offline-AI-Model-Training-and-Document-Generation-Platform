"""Temporary lockout after repeated failed sign-ins, per username and address."""

import hashlib

from django.conf import settings
from django.core.cache import cache


def _key(username: str, ip: str | None) -> str:
    digest = hashlib.sha256(f"{username.lower()}|{ip}".encode()).hexdigest()
    return f"login-failures:{digest}"


def is_locked(username, ip) -> bool:
    return cache.get(_key(username, ip), 0) >= settings.LOGIN_MAX_FAILURES


def record_failure(username, ip) -> None:
    key = _key(username, ip)
    if not cache.add(key, 1, settings.LOGIN_LOCKOUT_SECONDS):
        try:
            cache.incr(key)
        except ValueError:  # expired between the two calls
            cache.set(key, 1, settings.LOGIN_LOCKOUT_SECONDS)


def clear(username, ip) -> None:
    cache.delete(_key(username, ip))
