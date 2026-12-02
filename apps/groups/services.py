"""Speak/silent decision and bookkeeping for Nhóm Zalo (Day-1 MVP).

The full 5-step ladder in the plan (hard rules -> mention/quote -> Haiku classify -> wait
15 min -> speech budget) is built up over several days; Day 1 ships steps 1-2 and the
per-group budget, which already cover "only speak when directly asked, never spam".
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from .models import GroupMessage, GroupStatus, ZaloGroup


def get_or_create_group(channel, zalo_group_id: str, name: str = "") -> ZaloGroup:
    group, created = ZaloGroup.objects.get_or_create(
        tenant=channel.tenant,
        channel=channel,
        zalo_group_id=zalo_group_id,
        defaults={"name": name[:255], "data_origin": channel.data_origin},
    )
    if not created and name and group.name != name:
        group.name = name[:255]
        group.save(update_fields=["name", "updated_at"])
    return group


def mark_removed(channel, zalo_group_id: str) -> ZaloGroup | None:
    """The assistant was removed/kicked from the group: stop everything for it at once."""
    group = ZaloGroup.objects.filter(
        tenant=channel.tenant, channel=channel, zalo_group_id=zalo_group_id
    ).first()
    if group is None:
        return None
    group.status = GroupStatus.REMOVED
    group.removed_at = timezone.now()
    group.save(update_fields=["status", "removed_at", "updated_at"])
    return group


class SpeakDecision:
    def __init__(self, should_reply: bool, reason: str):
        self.should_reply = should_reply
        self.reason = reason


def decide(group: ZaloGroup, message: GroupMessage, now=None) -> SpeakDecision:
    """Step 1-2 of the ladder: hard rules, then the only two "clear signal" triggers.

    Everything else (plain chatter, chat between members, a mention of someone else) stays
    silent at this stage; richer classification comes in Day 2+.
    """
    now = now or timezone.now()
    if not group.is_active:
        return SpeakDecision(False, "group_not_active")
    if message.direction != GroupMessage.Direction.INBOUND:
        return SpeakDecision(False, "own_message")
    if not (message.mentions_me or message.replies_to_me):
        return SpeakDecision(False, "no_direct_signal")

    hour_ago = now - timedelta(hours=1)
    today_local = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    sent_hour = GroupMessage.objects.filter(
        group=group, direction=GroupMessage.Direction.OUTBOUND, created_at__gte=hour_ago
    ).count()
    if sent_hour >= group.max_replies_per_hour:
        return SpeakDecision(False, "rate_hour")
    sent_day = GroupMessage.objects.filter(
        group=group, direction=GroupMessage.Direction.OUTBOUND, created_at__gte=today_local
    ).count()
    if sent_day >= group.max_replies_per_day:
        return SpeakDecision(False, "rate_day")
    return SpeakDecision(True, "mentioned" if message.mentions_me else "quoted")
