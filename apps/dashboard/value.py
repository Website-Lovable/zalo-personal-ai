"""What the assistant did for a tenant over a period ("Giá trị tháng này", weekly email).

Only real data counts (CLAUDE.md rule 6): demo records never inflate the numbers. Every number
is a count of stored records, except ``minutes_saved``, an estimate built on the assumption
``VALUE_MINUTES_PER_AI_REPLY`` that is returned next to it so the UI can show it.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Count, Q
from django.utils import timezone

from apps.ai_engine.models import AIReplyLog
from apps.conversations.models import Conversation, Message
from apps.design.models import DesignImage
from apps.integrations.crs.models import CRSLead
from apps.music.models import Song
from common.audit import log_action
from common.models import DataOrigin

REAL = DataOrigin.REAL


def _aware(day: date) -> datetime:
    return timezone.make_aware(datetime.combine(day, datetime.min.time()))


def month_bounds(today: date | None = None) -> tuple[date, date]:
    """First day of this month and the day after ``today`` (month to date)."""
    today = today or timezone.localdate()
    return today.replace(day=1), today + timedelta(days=1)


def previous_month_bounds(today: date | None = None) -> tuple[date, date]:
    first = (today or timezone.localdate()).replace(day=1)
    return (first - timedelta(days=1)).replace(day=1), first


def period_value(tenant, start: date, end: date) -> dict:
    """Counts for ``start <= day < end`` (local dates)."""
    lo, hi = _aware(start), _aware(end)
    msgs = Message.objects.for_tenant(tenant).filter(
        data_origin=REAL, created_at__gte=lo, created_at__lt=hi
    )
    m = msgs.aggregate(
        messages_in=Count("id", filter=Q(direction="inbound")),
        approved_sent=Count(
            "id", filter=Q(direction="outbound", is_ai_generated=True, was_approved=True)
        ),
        conversations_served=Count("conversation", filter=Q(direction="inbound"), distinct=True),
    )
    ai_replies = (
        AIReplyLog.objects.for_tenant(tenant)
        .filter(data_origin=REAL, outcome="sent", created_at__gte=lo, created_at__lt=hi)
        .count()
    )
    leads = CRSLead.objects.for_tenant(tenant).filter(
        data_origin=REAL, captured_at__gte=lo, captured_at__lt=hi
    )
    lead_counts = leads.aggregate(
        leads=Count("phone", distinct=True),
        leads_in_crs=Count("phone", filter=Q(status=CRSLead.Status.SENT), distinct=True),
    )
    hot_leads = (
        Conversation.objects.for_tenant(tenant)
        .filter(data_origin=REAL, hot_lead_at__gte=lo, hot_lead_at__lt=hi)
        .count()
    )
    images = (
        DesignImage.objects.for_tenant(tenant)
        .filter(data_origin=REAL, status="sent", created_at__gte=lo, created_at__lt=hi)
        .count()
    )
    songs = (
        Song.objects.for_tenant(tenant)
        .filter(data_origin=REAL, status="sent", created_at__gte=lo, created_at__lt=hi)
        .count()
    )
    replies = ai_replies + m["approved_sent"]
    minutes_each = settings.VALUE_MINUTES_PER_AI_REPLY
    return {
        "start": start.isoformat(),
        "end": (end - timedelta(days=1)).isoformat(),
        "messages_in": m["messages_in"],
        "conversations_served": m["conversations_served"],
        "ai_replies": ai_replies,
        "approved_sent": m["approved_sent"],
        "leads": lead_counts["leads"],
        "leads_in_crs": lead_counts["leads_in_crs"],
        "hot_leads": hot_leads,
        "images_sent": images,
        "songs_sent": songs,
        "minutes_saved": round(replies * minutes_each),
        "minutes_per_reply": minutes_each,
    }


def month_value(tenant, today: date | None = None) -> dict:
    this = period_value(tenant, *month_bounds(today))
    last = period_value(tenant, *previous_month_bounds(today))
    return {"this_month": this, "last_month": last}


# --- Weekly email ------------------------------------------------------------------------


def weekly_text(tenant, value: dict) -> str:
    hours, minutes = divmod(value["minutes_saved"], 60)
    saved = f"{hours} giờ {minutes} phút" if hours else f"{minutes} phút"
    base = (settings.PUBLIC_BASE_URL or "").rstrip("/")
    lines = [
        f"Chào anh/chị, đây là báo cáo 7 ngày ({value['start']} → {value['end']}) "
        f"của {settings.PRODUCT_NAME} cho {tenant.name}:",
        "",
        f"• Khách nhắn đến: {value['conversations_served']} người, {value['messages_in']} tin",
        f"• AI tự trả lời: {value['ai_replies']} tin; anh/chị duyệt gửi: {value['approved_sent']}",
        f"• Khách để lại số điện thoại: {value['leads']} (đã vào CRS: {value['leads_in_crs']})",
        f"• Khách nóng (muốn mua/gặp): {value['hot_leads']}",
        f"• Ảnh AI thiết kế đã gửi: {value['images_sent']}; bài hát: {value['songs_sent']}",
        f"• Thời gian ước tính tiết kiệm: {saved} "
        f"(giả định {value['minutes_per_reply']:g} phút cho mỗi tin trả lời)",
        "",
        "Chỉ tính dữ liệu thật, không tính dữ liệu demo.",
    ]
    if base:
        lines.append(f"Xem chi tiết: {base}/app/#/")
    lines += ["", "Tắt email này: Hôm nay › thẻ Giá trị tháng này › Email báo cáo tuần."]
    return "\n".join(lines)


def weekly_email_on(tenant) -> bool:
    return (tenant.settings or {}).get("weekly_value_email", True) is not False


def send_weekly_email(tenant, today: date | None = None) -> str:
    """Email last week's value to the tenant's owners. Returns a short status."""
    from apps.accounts.models import User

    if not weekly_email_on(tenant):
        return "skip:off"
    today = today or timezone.localdate()
    value = period_value(tenant, today - timedelta(days=7), today)
    activity = value["messages_in"] + value["ai_replies"] + value["approved_sent"] + value["leads"]
    if not activity:
        return "skip:no_activity"
    emails = list(
        User.objects.filter(tenant=tenant, role="owner", is_active=True)
        .exclude(email="")
        .values_list("email", flat=True)
    )
    if not emails:
        return "skip:no_owner_email"
    sent = send_mail(
        subject=f"[{settings.PRODUCT_NAME}] Báo cáo tuần: {value['ai_replies']} tin AI trả lời, "
        f"{value['leads']} khách để lại số",
        message=weekly_text(tenant, value),
        from_email=None,
        recipient_list=emails,
        fail_silently=True,
    )
    status = "sent" if sent else "failed"
    log_action(
        "dashboard.weekly_value_email",
        tenant=tenant,
        changes={"status": status, "recipients": len(emails), "start": value["start"]},
    )
    return status
