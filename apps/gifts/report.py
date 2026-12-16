"""Báo cáo tuần của chương trình quà: 6 số đo trong phương án chủ đã duyệt."""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from apps.groups.models import GroupStatus, ZaloGroup

from .models import GiftPost, GiftRequest


def weekly_numbers(tenant, now=None) -> dict:
    now = now or timezone.now()
    since = now - timedelta(days=7)
    requests = GiftRequest.objects.filter(tenant=tenant, asked_at__gte=since)
    asked = requests.values("zalo_uid").distinct().count()
    invited = requests.exclude(invited_at=None).values("zalo_uid").distinct().count()
    delivered = requests.filter(status=GiftRequest.Status.DELIVERED).count()
    repeat = _repeat_count(tenant)
    groups = ZaloGroup.objects.filter(tenant=tenant, status=GroupStatus.ACTIVE, auto_send=True)
    members = sum(group.member_count for group in groups)
    posts = GiftPost.objects.filter(tenant=tenant, sent_at__gte=since)
    return {
        "groups": groups.count(),
        "members": members,
        "posts_sent": posts.filter(status=GiftPost.Status.SENT).count(),
        "posts_skipped": posts.filter(status=GiftPost.Status.SKIPPED).count(),
        "asked": asked,
        "invited": invited,
        "delivered": delivered,
        "repeat": repeat,
        "stopped": ZaloGroup.objects.filter(tenant=tenant, status=GroupStatus.PAUSED).count(),
        "removed": ZaloGroup.objects.filter(tenant=tenant, status=GroupStatus.REMOVED).count(),
    }


def _repeat_count(tenant) -> int:
    """Số người đã nhận quà từ lần thứ hai trở đi."""
    from django.db.models import Count

    rows = (
        GiftRequest.objects.filter(tenant=tenant, status=GiftRequest.Status.DELIVERED)
        .values("zalo_uid")
        .annotate(n=Count("id"))
        .filter(n__gte=2)
    )
    return rows.count()


def weekly_report_text(tenant, now=None) -> str:
    n = weekly_numbers(tenant, now)
    lines = [
        "📊 Báo cáo tuần chương trình Quà AI",
        f"• Nhóm đang chạy tự động: {n['groups']} (khoảng {n['members']} thành viên)",
        f"• Bài quà đã đăng: {n['posts_sent']}"
        + (f", bỏ lượt: {n['posts_skipped']}" if n["posts_skipped"] else ""),
        f"• Người xin quà: {n['asked']} · đã mời kết bạn: {n['invited']}"
        + f" · đã nhận quà: {n['delivered']}",
        f"• Người xin quà từ lần thứ hai: {n['repeat']}",
        f"• Nhóm đang tạm dừng: {n['stopped']} · nhóm đã mời trợ lý ra: {n['removed']}",
    ]
    return "\n".join(lines)
