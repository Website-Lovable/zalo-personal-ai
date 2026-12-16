"""Lịch chương trình quà: 9h thứ Hai / thứ Năm đăng bài, 9h thứ Sáu gửi chủ link duyệt.

Giờ ở đây là giờ Việt Nam (``TIME_ZONE``). Nếu máy tắt đúng 9h thì lượt đó BỎ, không đăng bù
muộn, và chủ được báo trước 9h15 (quyết định của chủ 16/12/2026).
"""

from __future__ import annotations

import logging
import random
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from apps.accounts.models import Tenant
from apps.groups.models import ZaloGroup

from . import services
from .models import GiftPost, GiftProgram, GiftRequest
from .report import weekly_report_text
from .rotation import week_start

logger = logging.getLogger(__name__)

#: Sau mốc này (phút kể từ 9h00) thì không đăng nữa, chỉ báo chủ.
LATE_MINUTES = 15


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
    """9h thứ Sáu: soạn 2 bài của tuần sau và nhắn chủ một link duyệt cả hai."""
    for tenant in _tenants_with_groups():
        program = GiftProgram.for_tenant(tenant)
        if not program.weekly_approval_enabled or not program.posts_enabled:
            continue
        week = week_start(timezone.localdate() + timedelta(days=3))
        try:
            posts = services.plan_week(tenant, week)
        except services.GiftFlowError as exc:
            services.notify_owner(tenant, f"Em chưa soạn được lịch quà tuần sau: {exc}")
            continue
        if all(post.status != GiftPost.Status.DRAFT for post in posts):
            continue
        lines = [
            f"🎁 Quà AI tuần {week.strftime('%d/%m')} - anh duyệt giúp em cả 2 bài:",
        ]
        for post in posts:
            lines.append(f"• {post.get_slot_display()} · {post.department} · {post.gift.title}")
        lines.append("")
        lines.append(f"Bấm vào đây để duyệt cả hai: {approval_url(posts[0])}")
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
    late = now.hour > 9 or (now.hour == 9 and now.minute > LATE_MINUTES)
    week = week_start(now.date())
    for tenant in _tenants_with_groups():
        program = GiftProgram.for_tenant(tenant)
        post = GiftPost.objects.filter(tenant=tenant, week_start=week, slot=slot).first()
        if post is None:
            continue
        if post.status in (GiftPost.Status.SENT, GiftPost.Status.SKIPPED):
            continue
        reason = ""
        if not program.posts_enabled:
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
                f"Em KHÔNG đăng bài quà {post.get_slot_display()} ({post.gift.title}). "
                f"Lý do: {reason}",
            )
            continue
        groups = services.eligible_groups(tenant)
        if not groups:
            post.status = GiftPost.Status.SKIPPED
            post.skip_reason = "Không có nhóm nào đang bật tự động gửi."
            post.save(update_fields=["status", "skip_reason", "updated_at"])
            continue
        # Giãn mỗi nhóm 1-3 phút để không gửi dồn một lúc (an toàn tài khoản Zalo).
        for index, group in enumerate(groups):
            countdown = 0 if index == 0 else index * random.randint(60, 180)  # noqa: S311 - send-timing jitter
            post_gift_to_group.apply_async((post.pk, group.pk), countdown=countdown)
        post.status = GiftPost.Status.SENT
        post.sent_at = timezone.now()
        post.posted_groups = 0
        post.save(update_fields=["status", "sent_at", "posted_groups", "updated_at"])
        post.gift.posted_count = post.gift.posted_count + 1
        post.gift.last_posted_at = timezone.now()
        post.gift.save(update_fields=["posted_count", "last_posted_at", "updated_at"])


@shared_task(ignore_result=True)
def post_gift_monday() -> None:
    post_gift_slot(GiftPost.Slot.MON)


@shared_task(ignore_result=True)
def post_gift_thursday() -> None:
    post_gift_slot(GiftPost.Slot.THU)


@shared_task(ignore_result=True)
def post_gift_to_group(post_id: int, group_id: int) -> None:
    post = GiftPost.objects.select_related("gift", "tenant").filter(pk=post_id).first()
    group = ZaloGroup.objects.select_related("channel", "tenant").filter(pk=group_id).first()
    if post is None or group is None:
        return
    if not group.is_active or not group.auto_send:
        return
    if not services.program_enabled(group.tenant):
        return
    try:
        services.post_to_group(post, group)
    except services.GiftFlowError as exc:
        logger.warning("Gift post failed for group %s: %s", group.pk, exc)
        services.notify_owner(
            group.tenant, f"Em không đăng được bài quà vào nhóm “{group}”. Lý do: {exc}"
        )
        return
    GiftPost.objects.filter(pk=post.pk).update(posted_groups=post.posted_groups + 1)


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
    services.deliver_gift(request, thread_id)
