"""Model signals -> urgent alerts (connected in apps.py). Every handler is best effort: an
alert problem must never break saving the record that triggered it."""

from __future__ import annotations

import logging

from django.db import transaction
from django.db.models.signals import post_save, pre_save

logger = logging.getLogger(__name__)
DOWN = ("restricted", "disconnected")


def _later(fn, *args):
    def run():
        try:
            fn(*args)
        except Exception:  # noqa: BLE001
            logger.warning("urgent alert failed", exc_info=True)

    transaction.on_commit(run)


def on_approval(sender, instance, created, **kwargs):
    if created and instance.kind == "escalation" and instance.status == "pending":
        from .alerts import on_escalation

        _later(on_escalation, instance)


def on_conversation(sender, instance, created, update_fields=None, **kwargs):
    if instance.is_hot_lead and update_fields and "is_hot_lead" in update_fields:
        from .alerts import on_hot_lead

        _later(on_hot_lead, instance)


def remember_channel_status(sender, instance, **kwargs):
    if instance.pk:
        instance._ops_old_status = (
            sender.objects.filter(pk=instance.pk).values_list("status", flat=True).first()
        )


def on_channel(sender, instance, created, **kwargs):
    old = getattr(instance, "_ops_old_status", None)
    if created or old != "active" or instance.status not in DOWN:
        return
    if not instance.is_active or instance.deleted_at is not None:
        return
    from .alerts import on_channel_down

    _later(on_channel_down, instance, instance.status)


def on_auto_stopped(sender, channel, **kwargs):
    from .alerts import on_channel_down

    _later(on_channel_down, channel, "restricted")


def connect():
    from apps.channels.models import Channel
    from apps.conversations.models import Conversation
    from apps.permissions.models import ApprovalQueue

    post_save.connect(on_approval, sender=ApprovalQueue, dispatch_uid="ops.alert.approval")
    post_save.connect(on_conversation, sender=Conversation, dispatch_uid="ops.alert.conversation")
    pre_save.connect(remember_channel_status, sender=Channel, dispatch_uid="ops.channel.pre")
    post_save.connect(on_channel, sender=Channel, dispatch_uid="ops.alert.channel")
    try:  # optional package (CLAUDE.md rule 2): no personal Zalo, no auto-stop signal
        from apps.channels.providers.personal_unofficial.control import (
            personal_channel_auto_stopped,
        )
    except ImportError:
        return
    personal_channel_auto_stopped.connect(on_auto_stopped, dispatch_uid="ops.alert.autostop")
