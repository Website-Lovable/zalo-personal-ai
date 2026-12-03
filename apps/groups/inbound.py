"""Turns a normalized ``group_message`` / ``group_removed`` event into stored rows.

Mirrors ``apps.conversations.inbound`` but deliberately does not touch ``Contact`` or
``Conversation``: a group has many senders who have not individually consented to being
tracked as contacts, so group data lives only in this app's own tables (CLAUDE.md rule 1
still applies: every row still carries ``tenant``).
"""

from __future__ import annotations

import logging

from django.db import transaction
from django.utils import timezone

from .models import GroupMessage
from .services import decide, get_or_create_group, mark_removed

logger = logging.getLogger(__name__)


def handle_group_message(channel, event) -> bool:
    msg = event.message
    if msg is None:
        return False
    raw = msg.raw or {}
    group_id = str(raw.get("group_id") or event.user_id or "")
    if not group_id:
        return False
    # ``msg.sender_name`` is the member who wrote the message, never the group's own name; the
    # name only ever comes from the group list sync (it used to overwrite the group's name
    # with whoever spoke last).
    group = get_or_create_group(channel, group_id)
    if not group.is_active:
        # Second line of defence: the sidecar's allowlist already keeps a bật=false group's
        # content from ever leaving the phone, so reaching here with an inactive group is
        # expected right after the owner turns one off, not a bug.
        return False
    direction = (
        GroupMessage.Direction.OUTBOUND if event.outbound else GroupMessage.Direction.INBOUND
    )
    message, created = GroupMessage.objects.get_or_create(
        idempotency_key=f"zalogroup:{group.pk}:{direction}:{msg.message_id}"[:255],
        defaults={
            "tenant": channel.tenant,
            "group": group,
            "direction": direction,
            "zalo_msg_id": msg.message_id[:100],
            "from_zalo_uid": msg.sender_id[:64],
            "from_name": msg.sender_name[:255],
            "text": msg.text or "",
            "mentions_me": bool(raw.get("mentions_me")),
            "replies_to_me": bool(raw.get("replies_to_me")),
            "quote_msg_id": str(raw.get("quote_msg_id") or "")[:100],
            "zalo_timestamp": msg.sent_at or timezone.now(),
            "data_origin": channel.data_origin,
        },
    )
    if not created:
        return False
    if event.outbound:
        return True  # the owner typed in the group directly; nothing to draft
    decision = decide(group, message)
    if decision.should_reply:
        from .tasks import generate_group_reply_draft

        transaction.on_commit(lambda: generate_group_reply_draft.delay(message.pk))
    else:
        logger.info("Group message %s: staying silent (%s)", message.pk, decision.reason)
    return True


def handle_group_removed(channel, event) -> bool:
    group = mark_removed(channel, str(event.user_id or ""))
    if group is not None:
        logger.warning("Assistant removed from group %s (channel %s)", group.pk, channel.pk)
    return group is not None
