"""Turns a normalized ``group_message`` / ``group_removed`` event into stored rows.

Mirrors ``apps.conversations.inbound`` but deliberately does not touch ``Contact`` or
``Conversation``: a group has many senders who have not individually consented to being
tracked as contacts, so group data lives only in this app's own tables (CLAUDE.md rule 1
still applies: every row still carries ``tenant``).
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import GroupMessage
from .services import RATE_REASONS, decide, get_or_create_group, mark_removed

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
    if event.outbound:
        echo_of = _app_reply_echoed_back(group, msg)
        if echo_of is not None:
            # Zalo dội tin của chính mình trở lại, và bản dội NÀY mới mang mã ``cliMsgId`` -
            # mã mà một tin trích dẫn trỏ tới. Lúc gửi Zalo chỉ trả ``msgId``, nên không ghi
            # lại ở đây thì "khách reply dưới tin quà nào" mãi mãi không tra ra được.
            _remember_cli_msg_id(echo_of, msg)
            return False
    message, created = GroupMessage.objects.get_or_create(
        idempotency_key=f"zalogroup:{group.pk}:{direction}:{msg.message_id}"[:255],
        defaults={
            "tenant": channel.tenant,
            "group": group,
            "direction": direction,
            "zalo_msg_id": msg.message_id[:100],
            "zalo_cli_msg_id": (getattr(msg, "cli_message_id", "") or "")[:100],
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
    if _handle_gift_programme(group, message):
        return True
    decision = decide(group, message)
    if decision.should_reply or decision.reason in RATE_REASONS:
        # Over budget still drafts: auto-send then holds it with the reason on the draft
        # (a human can send it later) rather than the question going unanswered unseen.
        from .tasks import generate_group_reply_draft

        transaction.on_commit(lambda: generate_group_reply_draft.delay(message.pk))
    else:
        logger.info("Group message %s: staying silent (%s)", message.pk, decision.reason)
    return True


def _handle_gift_programme(group, message) -> bool:
    """Chương trình quà bắt hai câu trong nhóm trước khi AI soạn trả lời.

    "DỪNG" (bất kỳ thành viên nào) tạm dừng đúng nhóm đó; "QUÀ" dưới bài quà được ghi lại và
    trao quà vào Zalo riêng. Trả về True khi đã xử lý xong, để AI không trả lời chồng lên.
    """
    from apps.gifts import services as gift_services

    text = message.text or ""
    if gift_services.is_stop_command(text, group):
        gift_services.stop_group(group, text)
        return True
    if group.channel.ai_off:
        return True  # AI switched off on this account: the message is stored, nobody answers
    if not gift_services.is_gift_request(text, group):
        return False
    if not gift_services.program_enabled(group.tenant):
        return False
    item = gift_services.item_for_message(group, message)
    if item is None:
        # Chưa có bài quà nào đang mở: nói một câu gọn thay vì để AI trả lời lúng túng
        # ("em chưa có thông tin cụ thể về món quà..." - anh Sơn gặp 17/12/2026).
        transaction.on_commit(lambda: gift_services.say_no_gift_open(group, message))
        return True
    request = gift_services.record_request(group, message)
    if request is None:
        # Đã xin đúng món này rồi: nhắc xem Zalo riêng (một lần), không im lặng.
        existing = gift_services.request_of(group, message, item)
        if existing is not None:
            transaction.on_commit(lambda: gift_services.say_already_sent(existing, message))
            return True
        return False
    # Không trao quà tức thì: chờ như một người thật vừa đọc tin rồi mới gõ (quy tắc thời
    # gian V5.13), sau đó mới gửi quà riêng và reply trong nhóm.
    wait = gift_services.serve_wait_seconds(request)
    from apps.gifts.tasks import serve_gift_request

    transaction.on_commit(
        lambda: serve_gift_request.apply_async((request.pk, message.pk), countdown=wait)
    )
    return True


def _app_reply_echoed_back(group, msg):
    """Tin này có phải bản dội lại của chính tin ứng dụng vừa gửi không.

    Zalo gửi tin của mình trở lại dưới dạng sự kiện outbound; đó vẫn là một tin, không phải
    tin thứ hai do chủ gõ. Trả về dòng đã lưu lúc gửi (để ghi thêm mã ``cliMsgId``), hoặc None.
    """
    sent = GroupMessage.objects.filter(
        group=group, direction=GroupMessage.Direction.OUTBOUND
    ).exclude(idempotency_key__startswith="zalogroup:")
    if msg.message_id:
        match = sent.filter(zalo_msg_id=msg.message_id).first()
        if match is not None:
            return match
    if not msg.text:
        return None
    since = timezone.now() - timedelta(minutes=5)
    return sent.filter(text=msg.text, created_at__gte=since).order_by("-created_at").first()


def _remember_cli_msg_id(message, msg) -> None:
    """Ghi mã ``cliMsgId`` của bản dội vào đúng dòng tin đã gửi."""
    cli = (getattr(msg, "cli_message_id", "") or "")[:100]
    fields = []
    if cli and message.zalo_cli_msg_id != cli:
        message.zalo_cli_msg_id = cli
        fields.append("zalo_cli_msg_id")
    if msg.message_id and not message.zalo_msg_id:
        message.zalo_msg_id = msg.message_id[:100]
        fields.append("zalo_msg_id")
    if fields:
        message.save(update_fields=[*fields, "updated_at"])


def handle_group_removed(channel, event) -> bool:
    group = mark_removed(channel, str(event.user_id or ""))
    if group is not None:
        logger.warning("Assistant removed from group %s (channel %s)", group.pk, channel.pk)
    return group is not None
