"""Khép lại cuộc trò chuyện riêng sau khi khách đã nhận quà.

Anh Sơn 16/12/2026: "thả tim khi khách nói lời cảm ơn khi nhận được quà, đồng thời nói câu
chốt trước lúc kết thúc cuộc thoại... sau đó kết thúc cuộc trò chuyện với cá nhân zalo đó,
trừ khi khách hỏi về tư vấn, hỏi về khóa học, hỏi về ứng dụng phần mềm AI, hỏi về giải pháp
AI... thì em mới tiếp tục tư vấn để có thông tin về nhu cầu của họ và có số điện thoại để gửi
CRS".

Nên chỉ một LỜI CẢM ƠN THUẦN mới đi đường này. Bất cứ câu hỏi nào - nhất là hỏi sang tư vấn,
khóa học, phần mềm hay giải pháp AI - vẫn chạy luồng tư vấn bình thường, vẫn xin nhu cầu và
số điện thoại để đẩy lead sang CRS.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import keywords
from .models import GiftRequest

logger = logging.getLogger(__name__)

#: Lời cảm ơn tính là "cảm ơn vì món quà" trong bao nhiêu ngày kể từ lúc trao quà.
WINDOW_DAYS = 7


def _delivered_request(conversation) -> GiftRequest | None:
    contact = getattr(conversation, "contact", None)
    uid = getattr(contact, "zalo_user_id", "")
    if not uid:
        return None
    since = timezone.now() - timedelta(days=WINDOW_DAYS)
    return (
        GiftRequest.objects.filter(
            tenant_id=conversation.tenant_id,
            zalo_uid=uid,
            status=GiftRequest.Status.DELIVERED,
            delivered_at__gte=since,
        )
        .select_related("gift", "group", "group__channel", "tenant")
        .order_by("-delivered_at")
        .first()
    )


def handle_thanks(message, conversation) -> bool:
    """Tin này là lời cảm ơn sau khi nhận quà và đã được xử lý xong chưa.

    True = thả tim + câu chốt đã được xếp lịch gửi, AI KHÔNG soạn trả lời chồng lên.
    """
    text = message.content or ""
    if not text.strip():
        return False
    if keywords.asks_about_services(text) or not keywords.is_thanks(text):
        return False
    request = _delivered_request(conversation)
    if request is None:
        return False
    from apps.ai_engine.pipeline import human_compose_seconds

    from .compose import closing_text
    from .tasks import close_gift_conversation, heart_only

    if request.closed_at:
        # Đã chốt rồi mà khách còn cảm ơn tiếp: chỉ thả tim, không nói thêm câu nào nữa -
        # cuộc trò chuyện này coi như đã khép (quy tắc "chỉ thả tim" của bộ não).
        transaction.on_commit(lambda: heart_only.apply_async((message.pk,), countdown=3))
        return True
    wait = int(round(human_compose_seconds(closing_text(""))))
    transaction.on_commit(
        lambda: close_gift_conversation.apply_async((request.pk, message.pk), countdown=wait)
    )
    return True


def enabled() -> bool:
    return bool(getattr(settings, "GIFT_CLOSE_AFTER_THANKS", True))
