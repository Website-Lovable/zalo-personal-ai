from __future__ import annotations

import logging
import random
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from apps.ai_engine.llm import LLMError, LLMMessage, get_llm_provider, record_usage

from .models import GroupMessage, GroupReplyDraft
from .services import APP_SENT_PREFIX

logger = logging.getLogger(__name__)

QUEUED_PREFIX = "Xếp hàng gửi"

#: Day-1 prompt: no course knowledge, no persona yet (Day 2+). Deliberately conservative —
#: this text waits for owner approval unless the owner turned on auto_send for that group
#: (CLAUDE.md rule 3).
_PROMPT = (
    "Bạn là trợ lý của chủ nhóm Zalo, soạn một câu trả lời NGẮN GỌN (1-3 câu, tiếng Việt) cho "
    "câu hỏi dưới đây trong nhóm. Không bịa số liệu, giá cả hay cam kết nào. Nếu không chắc "
    "chắn, hãy nói sẽ hỏi lại chủ nhóm thay vì đoán.\n\nCâu hỏi trong nhóm: {text}"
)


@shared_task(ignore_result=True)
def generate_group_reply_draft(group_message_id: int) -> None:
    message = (
        GroupMessage.objects.select_related("group", "tenant").filter(pk=group_message_id).first()
    )
    if message is None or not message.group.is_active:
        return
    if GroupReplyDraft.objects.filter(trigger_message=message).exists():
        return  # a retry of an already-handled task
    try:
        result = get_llm_provider("main").generate(
            [LLMMessage(role="user", content=_PROMPT.format(text=message.text[:2000]))],
            max_tokens=300,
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
        GroupReplyDraft.objects.select_related("group", "trigger_message")
        .filter(pk=draft_id)
        .first()
    )
    # A human may have approved, edited or rejected it while it waited in the queue.
    if draft is None or draft.status != GroupReplyDraft.Status.PENDING:
        return
    _auto_send(draft)
