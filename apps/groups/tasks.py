from __future__ import annotations

import logging
import random
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from apps.ai_engine.llm import LLMError, LLMMessage, get_llm_provider, record_usage

from .models import GroupMessage, GroupReplyDraft
from .persona import build_group_reply_prompt
from .services import APP_SENT_PREFIX

logger = logging.getLogger(__name__)

QUEUED_PREFIX = "Xếp hàng gửi"


@shared_task(ignore_result=True)
def generate_group_reply_draft(group_message_id: int) -> None:
    message = (
        GroupMessage.objects.select_related("group__channel", "tenant")
        .filter(pk=group_message_id)
        .first()
    )
    if message is None or not message.group.is_active or message.group.channel.ai_off:
        return
    if GroupReplyDraft.objects.filter(trigger_message=message).exists():
        return  # a retry of an already-handled task
    from apps.billing import free_period
    from apps.billing import usage as billing_usage

    if free_period.is_over(message.tenant):
        logger.info("Group reply draft for message %s skipped: free period over", message.pk)
        return
    if billing_usage.over_limit(message.tenant):
        logger.info("Group reply draft for message %s skipped: AI turn limit", message.pk)
        return
    try:
        result = get_llm_provider("main").generate(
            [
                LLMMessage(
                    role="user",
                    content=build_group_reply_prompt(
                        message.tenant, message.text[:2000], message.group
                    ),
                )
            ],
            max_tokens=300,
            # A short draft a person approves: the fast model is enough (cost plan 13/12/2026).
            model=settings.LLM_MODEL_FAST,
            effort="low",
        )
    except LLMError as exc:
        logger.warning("Group reply draft for message %s failed: %s", message.pk, exc)
        return
    record_usage(message.tenant, result, purpose="group_reply")
    if result.refused or not result.text.strip():
        return
    draft = GroupReplyDraft.objects.create(
        tenant=message.tenant,
        group=message.group,
        trigger_message=message,
        draft_text=result.text.strip()[:2000],
        mention_uid=message.from_zalo_uid,
        mention_name=message.from_name,
        data_origin=message.data_origin,
    )
    if message.group.auto_send:
        wait = _auto_send_wait(draft)
        if wait > 0:
            # Queue, never drop: replies to one group go out a few seconds apart so a lively
            # thread does not look like a bot burst to Zalo.
            draft.hold_reason = f"{QUEUED_PREFIX} (khoảng {int(wait)} giây)"
            draft.save(update_fields=["hold_reason"])
            auto_send_group_draft.apply_async((draft.pk,), countdown=wait)
        else:
            _auto_send(draft)


def _jitter(low: float, high: float) -> float:
    return random.uniform(low, high)  # noqa: S311 - send-timing jitter, not cryptography


def _auto_send_wait(draft: GroupReplyDraft) -> float:
    """Seconds to wait before this draft may go out: a random 5-10 s (configurable) after the
    previous reply in the group, plus one gap per reply already queued ahead of it."""
    low, high = getattr(settings, "ZALO_GROUP_SEND_GAP_SECONDS", (5, 10))
    if high <= 0:
        return 0
    now = timezone.now()
    last = (
        GroupMessage.objects.filter(
            group=draft.group,
            direction=GroupMessage.Direction.OUTBOUND,
            idempotency_key__startswith=APP_SENT_PREFIX,
        )
        .order_by("-created_at")
        .first()
    )
    wait = 0.0
    if last is not None:
        wait = max(0.0, _jitter(low, high) - (now - last.created_at).total_seconds())
    queued_ahead = (
        GroupReplyDraft.objects.filter(
            group=draft.group,
            status=GroupReplyDraft.Status.PENDING,
            hold_reason__startswith=QUEUED_PREFIX,
            created_at__gte=now - timedelta(minutes=10),
        )
        .exclude(pk=draft.pk)
        .count()
    )
    if queued_ahead:
        wait = max(wait, 0) + queued_ahead * _jitter(low, high)
    return wait


def _auto_send(draft: GroupReplyDraft) -> None:
    from .services import SendNotAllowed, send_draft

    try:
        send_draft(draft, text=draft.draft_text, user=None)
    except SendNotAllowed as exc:
        # Stays pending for a human, but says why instead of looking like nothing happened.
        draft.hold_reason = str(exc)[:255]
        draft.save(update_fields=["hold_reason"])
        logger.warning("Group draft %s not auto-sent: %s", draft.pk, exc)


@shared_task(ignore_result=True)
def auto_send_group_draft(draft_id: int) -> None:
    draft = (
        GroupReplyDraft.objects.select_related("group__channel", "trigger_message")
        .filter(pk=draft_id)
        .first()
    )
    # A human may have approved, edited or rejected it while it waited in the queue.
    if draft is None or draft.status != GroupReplyDraft.Status.PENDING:
        return
    if draft.group.channel.ai_off:
        draft.hold_reason = "AI đang tắt trên kênh Zalo này."
        draft.save(update_fields=["hold_reason"])
        return
    _auto_send(draft)


@shared_task(ignore_result=True)
def remember_group_added(
    channel_id: int, group_id: str, group_name: str, actor_id: str, actor_name: str
) -> None:
    """Trợ lý vừa được thêm vào một nhóm: nhớ nhóm đó và nhớ ai đã thêm.

    Chỉ ghi nhận, KHÔNG tự bật và KHÔNG tự chào: nhóm mặc định tắt cho tới khi chủ bật "Tự
    động gửi" (quyết định 02/12/2026). Lúc đó tin chào mới gửi, và nhắc đúng tên người này.
    """
    from apps.channels.models import Channel

    from .services import get_or_create_group

    channel = Channel.objects.filter(pk=channel_id).select_related("tenant").first()
    if channel is None or not group_id:
        return
    group = get_or_create_group(channel, group_id, group_name)
    fields = []
    if actor_id and group.added_by_uid != actor_id:
        group.added_by_uid = actor_id[:64]
        fields.append("added_by_uid")
    if actor_name and group.added_by_name != actor_name:
        group.added_by_name = actor_name[:255]
        fields.append("added_by_name")
    if fields:
        group.save(update_fields=[*fields, "updated_at"])
    logger.info("Assistant added to group %s by %s", group.pk, actor_id or "?")
