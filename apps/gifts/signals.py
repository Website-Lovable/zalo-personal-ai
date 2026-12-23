"""Trao quà khi chính khách nhắn riêng trước.

Quy tắc Zalo cá nhân (CLAUDE.md điều 2) là "chỉ trả lời người nhắn trước", nên quà không bao
giờ được đẩy vào tin riêng. Người xin quà trong nhóm được mời kết bạn; chỉ khi họ tự nhắn vào
Zalo riêng thì signal này mới gửi link quà cho đúng người đó.
"""

from __future__ import annotations

import logging

from django.db import transaction
from django.dispatch import receiver

from apps.conversations.inbound import inbound_message_received

logger = logging.getLogger(__name__)


@receiver(inbound_message_received, dispatch_uid="gifts.deliver_pending")
def deliver_pending(sender, message, conversation, channel, **kwargs):
    from . import services
    from .tasks import deliver_pending_gift

    contact = conversation.contact
    request = services.pending_for_uid(channel.tenant, channel, contact.zalo_user_id)
    if request is None:
        return
    thread_id = contact.zalo_user_id
    transaction.on_commit(lambda: deliver_pending_gift.delay(request.pk, thread_id))
