"""Celery tasks of the personal Zalo provider: keep the sidecar sessions attached."""

from __future__ import annotations

from celery import shared_task
from django.conf import settings
from django.core.cache import cache

from apps.channels.models import Channel, ChannelType


@shared_task(ignore_result=True)
def ensure_personal_sessions():
    """Beat job: re-attach personal Zalo sessions the sidecar lost (restart, dropped link)."""
    if not settings.ZALO_PERSONAL_UNOFFICIAL_ENABLED:
        return {}
    results: dict[str, int] = {}
    channels = Channel.objects.filter(
        channel_type=ChannelType.ZALO_PERSONAL, is_active=True, status=Channel.Status.ACTIVE
    )
    for channel in channels:
        outcome = _keep_one(channel)
        results[outcome] = results.get(outcome, 0) + 1
    return results


@shared_task(ignore_result=True)
def ensure_personal_session(channel_id: int):
    channel = Channel.objects.filter(
        pk=channel_id, channel_type=ChannelType.ZALO_PERSONAL, is_active=True
    ).first()
    return _keep_one(channel) if channel is not None else None


def _keep_one(channel) -> str:
    from . import control

    lock = f"zalo-personal-keep-{channel.pk}"
    if not cache.add(lock, 1, timeout=60):
        return "busy"  # another worker is restoring this session right now
    try:
        return control.keep_session(channel)
    finally:
        cache.delete(lock)
