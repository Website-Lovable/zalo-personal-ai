"""Urgent alerts to the owner: on Zalo (from one of the tenant's own accounts to the owner's
main account, the same path as the CRS lead notice) and in the browser (WebSocket event
``alert.urgent``, shown as a system notification by the admin UI).

Three kinds (V6.0 GĐ4, owner's choice 08/12): a customer needs a person, a Zalo channel
stopped working, a hot lead. Each alert has a key; the same key is not raised again within
its repeat window, and Zalo alerts are capped per day so an outage never floods the owner.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from types import SimpleNamespace

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from common.audit import log_action

from .models import AlertSettings, UrgentAlert

logger = logging.getLogger(__name__)

# How long the same key stays quiet. Channel down repeats once a day while it lasts.
REPEAT = {
    UrgentAlert.Kind.HUMAN_NEEDED: timedelta(days=30),
    UrgentAlert.Kind.HOT_LEAD: timedelta(days=30),
    UrgentAlert.Kind.CHANNEL_DOWN: timedelta(hours=24),
}
SWITCH = {
    UrgentAlert.Kind.HUMAN_NEEDED: "on_human_needed",
    UrgentAlert.Kind.HOT_LEAD: "on_hot_lead",
    UrgentAlert.Kind.CHANNEL_DOWN: "on_channel_down",
}


def raise_alert(tenant, kind: str, key: str, title: str, body: str = "", href: str = ""):
    """Record + broadcast one alert; the Zalo message goes out from a Celery job.

    Returns the new ``UrgentAlert`` or None (switched off, or already raised recently).
    """
    from apps.dashboard.notifications import notify

    if tenant is None or not getattr(tenant, "is_active", True):
        return None
    config = AlertSettings.for_tenant(tenant)
    if not getattr(config, SWITCH[kind]):
        return None
    since = timezone.now() - REPEAT[kind]
    if UrgentAlert.objects.filter(tenant=tenant, key=key, created_at__gte=since).exists():
        return None
    alert = UrgentAlert.objects.create(
        tenant=tenant, kind=kind, key=key[:100], title=title[:200], body=body[:500], href=href
    )
    notify(
        tenant.pk,
        "alert.urgent",
        scope=alert,
        id=alert.pk,
        kind=kind,
        title=alert.title,
        body=alert.body,
        href=href,
    )
    from .tasks import send_alert_zalo

    transaction.on_commit(lambda: send_alert_zalo.delay(alert.pk))
    return alert


def zalo_target(tenant):
    """(channel, zalo_user_id) the alert goes to: the alert settings, else the CRS
    lead-notice target of this tenant. (None, "") when nothing is set."""
    config = AlertSettings.for_tenant(tenant)
    if config.notify_channel_id and config.notify_zalo_user_id:
        return config.notify_channel, config.notify_zalo_user_id
    try:
        from apps.integrations.crs.models import CRSSettings
    except ImportError:  # pragma: no cover - CRS app always installed here
        return None, ""
    crs = CRSSettings.objects.filter(tenant=tenant).select_related("notify_channel").first()
    if crs and crs.notify_channel_id and crs.notify_zalo_user_id:
        return crs.notify_channel, crs.notify_zalo_user_id
    return None, ""


def send_zalo(alert: UrgentAlert) -> str:
    """Send one alert on Zalo. Returns the status stored on the alert."""
    from apps.integrations.crs.services import notify_owner_zalo

    config = AlertSettings.for_tenant(alert.tenant)
    if not config.zalo_enabled:
        return "zalo:off"
    channel, user_id = zalo_target(alert.tenant)
    if channel is None:
        return "zalo:not_configured"
    if channel.deleted_at is not None or channel.status != "active":
        return "zalo:channel_not_active"
    day_ago = timezone.now() - timedelta(hours=24)
    sent = UrgentAlert.objects.filter(
        tenant=alert.tenant, created_at__gte=day_ago, zalo_status="zalo:ok"
    ).count()
    if sent >= config.daily_zalo_cap:
        return "zalo:daily_cap"
    text = f"⚠️ {alert.title}"
    if alert.body:
        text += f"\n{alert.body}"
    text += f"\n({settings.PRODUCT_NAME} - cảnh báo tự động)"
    target = SimpleNamespace(
        tenant_id=alert.tenant_id, notify_channel=channel, notify_zalo_user_id=user_id
    )
    status = notify_owner_zalo(target, text)
    log_action("ops.alert_sent", obj=alert, changes={"kind": alert.kind, "via": status})
    return status


# --- Triggers -------------------------------------------------------------------------------


def on_escalation(approval) -> None:
    contact = approval.contact.display_name if approval.contact_id else "Một khách"
    raise_alert(
        approval.tenant,
        UrgentAlert.Kind.HUMAN_NEEDED,
        f"approval:{approval.pk}",
        f"{contact} cần người xử lý",
        f"Mở {settings.PRODUCT_NAME} › Việc cần làm để trả lời khách.",
        "#/work?tab=human",
    )


def on_hot_lead(conversation) -> None:
    contact = conversation.contact.display_name if conversation.contact_id else "Một khách"
    keyword = conversation.hot_lead_keyword
    raise_alert(
        conversation.tenant,
        UrgentAlert.Kind.HOT_LEAD,
        f"conv:{conversation.pk}",
        f"Khách tiềm năng nóng: {contact}",
        f"Khách nhắn “{keyword}”. Nên liên hệ ngay." if keyword else "Nên liên hệ ngay.",
        f"#/conversations/{conversation.pk}",
    )


CHANNEL_DOWN_TEXT = {
    "restricted": "bị hạn chế hoặc tự dừng, AI không trả lời trên kênh này",
    "disconnected": "mất kết nối với Zalo, cần quét lại mã QR",
    "session_lost": "mất phiên đăng nhập Zalo, cần quét lại mã QR",
}


def on_channel_down(channel, reason: str) -> None:
    raise_alert(
        channel.tenant,
        UrgentAlert.Kind.CHANNEL_DOWN,
        f"channel:{channel.pk}:{reason}",
        f"Kênh “{channel.name}” {CHANNEL_DOWN_TEXT.get(reason, 'ngừng hoạt động')}",
        "Xem Sức khỏe hệ thống để biết cách khắc phục.",
        "#/health",
    )
