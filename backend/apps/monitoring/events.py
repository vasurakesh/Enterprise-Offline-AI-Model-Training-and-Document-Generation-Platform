"""Live events for browsers. Each capability has a channel group; a socket joins the ones its
user holds, so an event only reaches people who may see it."""

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

logger = logging.getLogger(__name__)


def group_name(capability: str) -> str:
    return f"can.{capability}"


def _send(group: str, message: dict):
    try:
        async_to_sync(get_channel_layer().group_send)(group, message)
    except Exception:  # live updates are a convenience: losing one must not fail the work itself
        logger.warning("Could not send a live update", exc_info=True)


def publish(capability: str, kind: str, data: dict):
    _send(group_name(capability), {"type": "push", "event": {"type": kind, "data": data}})


def disconnect_user(user_id: int):
    """Closes the user's sockets, so they reconnect with their current permissions."""
    _send(f"user.{user_id}", {"type": "kick"})
