"""Lịch chương trình quà: 9h thứ Ba / thứ Năm / thứ Bảy đăng bài, 15h thứ Hai gửi chủ link duyệt.

Giờ ở đây là giờ Việt Nam (``TIME_ZONE``). Nếu máy tắt đúng 9h thì lượt đó BỎ, không đăng bù
muộn, và chủ được báo trước 9h15 (quyết định của chủ 16/12/2026).
"""

from __future__ import annotations

import logging
import random
from datetime import date, timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from apps.accounts.models import Tenant
from apps.groups.models import ZaloGroup

from . import services
from .models import GiftPost, GiftPostItem, GiftProgram, GiftRequest
from .report import weekly_report_text
from .rotation import week_start

logger = logging.getLogger(__name__)

#: Sau mốc này (phút kể từ 9h00) thì không đăng nữa, chỉ báo chủ.
LATE_MINUTES = 15

#: Thứ trong tuần của mỗi ô, theo ``date.weekday()`` (thứ Hai = 0).
SLOT_WEEKDAY = {
    GiftPost.Slot.TUE: 1,
    GiftPost.Slot.THU: 3,
    GiftPost.Slot.SAT: 5,
}


def slot_date(post: GiftPost) -> date:
    """Ngày lẽ ra phải đăng bài này."""
    return post.week_start + timedelta(days=SLOT_WEEKDAY[post.slot])


def _tenants_with_groups() -> list[Tenant]:
    ids = (
        ZaloGroup.objects.filter(status="active", auto_send=True)
        .values_list("tenant_id", flat=True)
        .distinct()
    )
    return list(Tenant.objects.filter(pk__in=list(ids), is_active=True))


def approval_url(post: GiftPost) -> str:
    base = (settings.PUBLIC_BASE_URL or "").rstrip("/")
    return f"{base}/qua-tuan/{post.approval_token}/"


@shared_task(ignore_result=True)
def prepare_weekly_approval() -> None:
    """15h thứ Hai: soạn 3 bài của chính tuần đó và nhắn chủ một link duyệt cả ba."""
    for tenant in _tenants_with_groups():
        program = GiftProgram.for_tenant(tenant)
        if not program.weekly_approval_enabled or not program.posts_enabled:
            continue
        week = week_start(timezone.localdate())
        try:
            posts = services.plan_week(tenant, week)
        except services.GiftFlowError as exc:
            services.notify_owner(tenant, f"Em chưa soạn được lịch quà tuần sau: {exc}")
            continue
        if all(post.status != GiftPost.Status.DRAFT for post in posts):
            continue
        lines = [
            f"🎁 Quà AI tuần {week.strftime('%d/%m')} - anh duyệt giúp em cả 3 bài:",
        ]
        for post in posts:
            for item in post.items.select_related("gift"):
                lines.append(f"• {post.get_slot_display()} · {item.department} · {item.gift.title}")
            if not post.items.exists():
                lines.append(f"• {post.get_slot_display()}: {post.skip_reason or 'không có quà'}")
        lines.append("")
        lines.append(f"Bấm vào đây để duyệt cả ba: {approval_url(posts[0])}")
        lines.append("")
        lines.append(weekly_report_text(tenant))
        status = services.notify_owner(tenant, "\n".join(lines))
        if not str(status).startswith("zalo:ok"):
            # Gửi hỏng (kênh báo tin đã ngắt, chưa cấu hình...) thì KHÔNG ghi là đã gửi,
            # để lần chạy sau còn thử lại và anh không tưởng là đã nhận được link.
            logger.warning(
                "Gift weekly approval not delivered for tenant %s: %s", tenant.pk, status
            )
            continue
        program.last_approval_sent_at = timezone.now()
        program.save(update_fields=["last_approval_sent_at", "updated_at"])


@shared_task(ignore_result=True)
def post_gift_slot(slot: str) -> None:
    """9h thứ Hai hoặc thứ Năm: đăng bài đã duyệt vào mọi nhóm đang chạy + tự động gửi."""
    now = timezone.localtime()
    if now.date().weekday() != SLOT_WEEKDAY[slot]:
        # Beat chạy bù một lịch đã lỡ: hôm nay không phải ngày của ô này, mà "tuần này" đã sang
        # tuần mới, nên đăng tiếp sẽ bốc nhầm bài của tuần sau (sự việc 21/12/2026). Bỏ lượt chạy,
        # KHÔNG đụng vào bài - bài vẫn phải đi đúng ngày của nó.
        logger.warning("Stray %s gift run on %s; ignored", slot, now.date())
        for tenant in _tenants_with_groups():
            services.notify_owner(
                tenant,
                f"Máy vừa gọi nhầm lượt quà {GiftPost.Slot(slot).label} vào hôm nay "
                f"({now.strftime('%d/%m %H:%M')}) nên em bỏ qua. Bài vẫn giữ để đăng đúng ngày ạ.",
            )
        return
    late = now.hour > 9 or (now.hour == 9 and now.minute > LATE_MINUTES)
    week = week_start(now.date())
    for tenant in _tenants_with_groups():
        program = GiftProgram.for_tenant(tenant)
        post = GiftPost.objects.filter(tenant=tenant, week_start=week, slot=slot).first()
        if post is None:
            continue
        if post.status in (GiftPost.Status.SENT, GiftPost.Status.SKIPPED):
            continue
        items = list(post.items.select_related("gift"))
        reason = ""
        if not items:
            reason = post.skip_reason or "Lượt này không có món quà nào."
        elif not program.posts_enabled:
            reason = "Công tắc chung đang tắt."
        elif post.status != GiftPost.Status.APPROVED:
            reason = "Anh chưa bấm duyệt bài này."
        elif late:
            reason = f"Máy không chạy đúng 9h (lúc này {now.strftime('%H:%M')}), em bỏ lượt này."
        if reason:
            post.status = GiftPost.Status.SKIPPED
            post.skip_reason = reason[:200]
            post.save(update_fields=["status", "skip_reason", "updated_at"])
            services.notify_owner(
                tenant,
                f"Em KHÔNG đăng quà {post.get_slot_display()}. Lý do: {reason}",
            )
            continue
        groups = services.eligible_groups(tenant)
        if not groups:
            post.status = GiftPost.Status.SKIPPED
            post.skip_reason = "Không có nhóm nào đang bật tự động gửi."
            post.save(update_fields=["status", "skip_reason", "updated_at"])
            continue
        # Giãn mỗi tin 1-3 phút (mỗi nhóm, mỗi món) để không gửi dồn một lúc.
        step = 0
        for group in groups:
            for item in items:
                countdown = 0 if step == 0 else step * random.randint(60, 180)  # noqa: S311 - send-timing jitter
                post_gift_to_group.apply_async((item.pk, group.pk), countdown=countdown)
                step += 1
        post.status = GiftPost.Status.SENT
        post.sent_at = timezone.now()
        post.posted_groups = len(groups)
        post.save(update_fields=["status", "sent_at", "posted_groups", "updated_at"])
        if all(group.is_test for group in groups):
            # Lượt này chỉ vào nhóm thử: không khóa món quà, để còn dùng cho nhóm khách thật.
            logger.info("Gift post %s went to test groups only; gifts stay available", post.pk)
            continue
        now_ts = timezone.now()
        for item in items:
            # Khoá món quà lại: đã gửi vào nhóm khách thật thì không bao giờ chọn lại.
            item.gift.posted_count = item.gift.posted_count + 1
            item.gift.last_posted_at = now_ts
            item.gift.save(update_fields=["posted_count", "last_posted_at", "updated_at"])


@shared_task(ignore_result=True)
def introduce_group_task(group_id: int) -> None:
    """Chào nhóm mới một lần, ngay khi chủ bật tự động gửi cho nhóm đó."""
    group = ZaloGroup.objects.select_related("channel", "tenant").filter(pk=group_id).first()
    if group is None or group.introduced_at or not group.auto_send or not group.is_active:
        return
    if group.channel.ai_off:
        return
    if not services.program_enabled(group.tenant):
        return
    try:
        services.introduce_group(group)
    except services.GiftFlowError as exc:
        logger.warning("Could not introduce in group %s: %s", group.pk, exc)


@shared_task(ignore_result=True)
def post_gift_tuesday() -> None:
    post_gift_slot(GiftPost.Slot.TUE)


@shared_task(ignore_result=True)
def post_gift_thursday() -> None:
    post_gift_slot(GiftPost.Slot.THU)


@shared_task(ignore_result=True)
def post_gift_saturday() -> None:
    post_gift_slot(GiftPost.Slot.SAT)


@shared_task(ignore_result=True)
def sweep_missed_slots() -> None:
    """Rà lượt đã qua ngày mà chưa đăng: đánh dấu bỏ lượt và BÁO CHỦ, không im lặng.

    19/12/2026 máy tắt cả ngày nên lượt quà ra mắt không chạy; vì ``post_gift_slot`` chưa từng
    chạy hôm đó nên cũng chưa từng báo ai, bài cứ nằm im ở trạng thái đã duyệt. Vòng rà này là
    con mắt thứ hai, không phụ thuộc vào beat của chính lượt đó.
    """
    today = timezone.localtime().date()
    posts = GiftPost.objects.filter(
        status__in=(GiftPost.Status.DRAFT, GiftPost.Status.APPROVED)
    ).select_related("tenant")
    for post in posts:
        due = slot_date(post)
        if due >= today:
            continue
        if post.status == GiftPost.Status.DRAFT:
            reason = f"Lượt {due:%d/%m} trôi qua mà bài chưa được anh bấm duyệt."
        else:
            reason = f"Máy không chạy được lúc 9h ngày {due:%d/%m}, lượt này đã trôi qua."
        post.status = GiftPost.Status.SKIPPED
        post.skip_reason = reason[:200]
        post.save(update_fields=["status", "skip_reason", "updated_at"])
        logger.warning("Gift post %s was missed (due %s); marked skipped", post.pk, due)
        services.notify_owner(
            post.tenant,
            f"Em báo muộn một việc: lượt quà {post.get_slot_display()} ngày {due:%d/%m} "
            f"KHÔNG đăng được. Lý do: {reason}",
        )


@shared_task(ignore_result=True)
def post_gift_to_group(item_id: int, group_id: int) -> None:
    item = GiftPostItem.objects.select_related("gift", "post", "tenant").filter(pk=item_id).first()
    group = ZaloGroup.objects.select_related("channel", "tenant").filter(pk=group_id).first()
    if item is None or group is None:
        return
    if not group.is_active or not group.auto_send or group.channel.ai_off:
        return
    if not services.program_enabled(group.tenant):
        return
    try:
        services.post_item_to_group(item, group)
    except services.GiftFlowError as exc:
        logger.warning("Gift post failed for group %s: %s", group.pk, exc)
        services.notify_owner(
            group.tenant,
            f"Em không đăng được quà “{item.gift.title}” vào nhóm “{group}”. Lý do: {exc}",
        )


@shared_task(ignore_result=True)
def deliver_pending_gift(request_id: int, thread_id: str) -> None:
    """Khách đã nhắn riêng trước -> gửi link quà cho đúng người đó."""
    request = (
        GiftRequest.objects.select_related("gift", "group", "group__channel", "tenant")
        .filter(pk=request_id)
        .first()
    )
    if request is None or request.status == GiftRequest.Status.DELIVERED:
        return
    if request.group.channel.ai_off:
        return
    services.deliver_gift(request, thread_id)


@shared_task(ignore_result=True)
def handle_friend_request(channel_id: int, zalo_uid: str) -> None:
    """Khách gửi lời mời kết bạn -> đồng ý, để còn gửi quà riêng khi họ nhắn trước.

    Chỉ đồng ý, KHÔNG nhắn gì: quy tắc "chỉ trả lời người nhắn trước" vẫn giữ nguyên.
    """
    from apps.channels.models import Channel

    channel = Channel.objects.filter(pk=channel_id).select_related("tenant").first()
    if channel is None or not zalo_uid or channel.ai_off:
        return
    program = GiftProgram.for_tenant(channel.tenant)
    if not program.auto_accept_friends:
        return
    try:
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            SidecarError,
            get_adapter,
        )
    except ImportError:  # gói Zalo cá nhân có thể gỡ ra (CLAUDE.md quy tắc 2)
        return
    try:
        accepted = get_adapter().accept_friend(channel, zalo_uid)
    except (RestrictionDetected, SidecarError) as exc:
        logger.warning("Accept friend %s failed: %s", zalo_uid, exc)
        return
    logger.info("Friend request from %s: %s", zalo_uid, "accepted" if accepted else "not accepted")


@shared_task(ignore_result=True)
def serve_gift_request(request_id: int, group_message_id: int) -> None:
    """Một lượt xin quà trong nhóm: gửi quà vào Zalo riêng rồi báo lại trong nhóm.

    Anh Sơn 16/12/2026: không bắt khách kết bạn mới được nhận quà - cứ reply/gõ "QUÀ" là em
    gửi thẳng vào Zalo riêng, xong reply trong nhóm báo họ mở Zalo cá nhân ra xem. Chỉ khi
    Zalo của khách chặn tin người lạ (gửi riêng không sang được) thì mới nhờ họ kết bạn.

    Nhịp gửi theo đúng quy tắc thời gian V5.13: đọc tin vài giây rồi "gõ" theo độ dài tin,
    chứ không bắn ra tức thì ("hiện tại anh đang thấy sau khi reply QUÀ lập tức gửi luôn,
    không giống hành vi của người thật").
    """
    from apps.groups.models import GroupMessage

    request = (
        GiftRequest.objects.select_related("gift", "group", "group__channel", "tenant")
        .filter(pk=request_id)
        .first()
    )
    message = GroupMessage.objects.filter(pk=group_message_id).first()
    if request is None or message is None:
        return
    if request.status in (GiftRequest.Status.DELIVERED, GiftRequest.Status.INVITED):
        return  # một lần chạy trước đã lo xong lượt này
    group = request.group
    if not group.is_active or not services.program_enabled(group.tenant):
        return
    if group.channel.ai_off:
        return
    sent = services.deliver_gift(request, request.zalo_uid)
    if sent:
        services.confirm_in_group(request, message)
        return
    # Không gửi riêng được: nói rõ lý do trong nhóm và mời kết bạn (đường dự phòng).
    services.invite_requester(request, message)


@shared_task(ignore_result=True)
def close_gift_conversation(request_id: int, message_id: int) -> None:
    """Khách cảm ơn sau khi nhận quà: thả tim + một câu chốt rồi khép lượt này lại."""
    from apps.conversations.models import Message

    request = (
        GiftRequest.objects.select_related("gift", "group", "group__channel", "tenant")
        .filter(pk=request_id)
        .first()
    )
    message = (
        Message.objects.select_related("conversation", "conversation__contact")
        .filter(pk=message_id)
        .first()
    )
    if request is None or message is None or request.closed_at:
        return
    if message.conversation.channel.ai_off:
        return
    services.close_after_thanks(request, message.conversation, message)


@shared_task(ignore_result=True)
def heart_only(message_id: int) -> None:
    """Chỉ thả tim vào tin của khách, không nói thêm (cuộc thoại đã được chốt)."""
    from apps.conversations.models import Message

    message = (
        Message.objects.select_related("conversation", "conversation__contact")
        .filter(pk=message_id)
        .first()
    )
    if message is None or message.conversation.channel.ai_off:
        return
    try:
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            SidecarError,
            get_adapter,
        )
    except ImportError:  # gói Zalo cá nhân có thể gỡ ra (CLAUDE.md quy tắc 2)
        return
    conversation = message.conversation
    try:
        get_adapter().react(
            conversation.channel,
            conversation.contact.zalo_user_id,
            message.zalo_message_id,
            message.zalo_cli_message_id,
            services.HEART_ICON,
        )
    except (RestrictionDetected, SidecarError) as exc:
        logger.info("Heart-only reaction failed for message %s: %s", message_id, exc)
