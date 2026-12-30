import time

from celery import shared_task
from django.conf import settings
from django.core.cache import cache

from .observability import HEARTBEAT_KEY


@shared_task
def heartbeat():
    """Run by beat every minute: proves broker, beat and a worker are all alive."""
    cache.set(HEARTBEAT_KEY, time.time(), timeout=24 * 3600)
    return True


# Cache keys for alert de-duplication (suppress repeat emails during an outage).
_ALERT_SENT_KEY = "zalo-ai:alert-sent:{kind}"
_LLM_ALERT_KEY = "zalo-ai:llm-alert-sent:{tenant_id}"


@shared_task
def alert_health_check():
    """Run every 60s. Send email to owners when the app or personal Zalo goes silent.

    Two alert types:
    - 'heartbeat_down': heartbeat_age > ALERT_DOWN_MINUTES → app/worker is down.
    - 'personal_disconnect:<channel_id>': personal channel not seen for
       ALERT_PERSONAL_DISCONNECT_MINUTES → sidecar disconnected.
    """

    from .observability import heartbeat_age_seconds

    # --- heartbeat / worker check -------------------------------------------
    age = heartbeat_age_seconds()
    limit_seconds = settings.ALERT_DOWN_MINUTES * 60
    alert_key = _ALERT_SENT_KEY.format(kind="heartbeat_down")
    cooldown = settings.LLM_ALERT_COOLDOWN_HOURS * 3600

    if age is None or age > limit_seconds:
        if not cache.get(alert_key):
            subject = f"[{settings.PRODUCT_NAME}] ⚠️ Worker/Beat không phản hồi"
            body = (
                f"Celery heartbeat cuối cùng cách đây "
                f"{int(age) if age is not None else '?'} giây "
                f"(ngưỡng {limit_seconds}s).\n"
                "Kiểm tra Docker Desktop trên máy SONNGUYEN:\n"
                "  docker compose ps\n"
                "  docker compose up -d\n"
            )
            _send_alert_email(subject, body, settings)
            cache.set(alert_key, 1, timeout=cooldown)
    else:
        cache.delete(alert_key)

    # --- personal channel disconnect check ----------------------------------
    # Checks whether personal channels have dropped from ACTIVE to DISCONNECTED.
    if not getattr(settings, "ZALO_PERSONAL_UNOFFICIAL_ENABLED", False):
        return

    try:
        from apps.channels.models import Channel, ChannelType
    except ImportError:
        return

    for channel in Channel.objects.filter(
        channel_type=ChannelType.ZALO_PERSONAL,
        is_active=True,
        status=Channel.Status.DISCONNECTED,
    ):
        disc_key = _ALERT_SENT_KEY.format(kind=f"personal_disconnect:{channel.pk}")
        if not cache.get(disc_key):
            subject = f"[{settings.PRODUCT_NAME}] ⚠️ Kênh Zalo cá nhân mất kết nối ({channel.name})"
            body = (
                f"Kênh {channel.name} (ID {channel.pk}) đang ở trạng thái DISCONNECTED.\n"
                "Vào ứng dụng → Kênh Zalo → Kết nối → Quét lại QR.\n"
            )
            _send_alert_email(subject, body, settings)
            cache.set(disc_key, 1, timeout=cooldown)

    # Clear alert for channels that come back online.
    for channel in Channel.objects.filter(
        channel_type=ChannelType.ZALO_PERSONAL,
        is_active=True,
        status=Channel.Status.ACTIVE,
    ):
        cache.delete(_ALERT_SENT_KEY.format(kind=f"personal_disconnect:{channel.pk}"))


def _send_alert_email(subject: str, body: str, settings) -> None:
    """Send an alert to all ERROR_EMAIL_TO addresses (same list as ADMINS)."""
    from django.core.mail import send_mail

    recipients = [addr for _, addr in (settings.ADMINS or [])]
    if not recipients:
        return
    try:
        send_mail(
            subject,
            body,
            settings.DEFAULT_FROM_EMAIL,
            recipients,
            fail_silently=True,
        )
    except Exception:  # noqa: BLE001 S110
        pass


LLM_DOWN_ADVICE = {
    "billing": (
        f"[{settings.PRODUCT_NAME}] Hết tiền API Claude - AI ngừng trả lời khách",
        "Tài khoản Anthropic (Claude API) đã hết số dư, mọi tin mới đều không trả lời được. "
        "Nạp tiền hoặc bật tự nạp tại https://console.anthropic.com/settings/billing",
    ),
    "auth": (
        f"[{settings.PRODUCT_NAME}] Khóa API Claude không dùng được",
        "ANTHROPIC_API_KEY trong .env sai, hết hạn hoặc bị thu hồi. Tạo khóa mới tại "
        "https://console.anthropic.com/settings/keys rồi khởi động lại máy chủ.",
    ),
    "other": (
        f"[{settings.PRODUCT_NAME}] AI tạm thời không trả lời được",
        "AI đã thử lại nhưng vẫn lỗi. Vui lòng kiểm tra API key hoặc liên hệ hỗ trợ.",
    ),
}


@shared_task
def notify_llm_down(tenant_id: int, error: str, kind: str = "other") -> None:
    """Send a one-per-hour email to the tenant's owners when LLM calls fail.

    ``kind`` = billing means the Anthropic credit is used up: every reply fails until the
    owner tops up, so the mail says exactly that (09/12/2026)."""
    from django.core.mail import send_mail

    from apps.accounts.models import User

    cooldown = settings.LLM_ALERT_COOLDOWN_HOURS * 3600
    key = _LLM_ALERT_KEY.format(tenant_id=tenant_id)
    if cache.get(key):
        return
    cache.set(key, 1, timeout=cooldown)

    owners = list(
        User.objects.filter(tenant_id=tenant_id, role="owner")
        .values_list("email", flat=True)
        .distinct()
    )
    if not owners:
        return
    try:
        subject, advice = LLM_DOWN_ADVICE.get(kind, LLM_DOWN_ADVICE["other"])
        send_mail(
            subject,
            (
                f"Lỗi LLM: {error[:300]}\n\n{advice}\n\n"
                "Tin của khách đang nằm ở Việc cần làm › Cần người xử lý.\n"
            ),
            settings.DEFAULT_FROM_EMAIL,
            owners,
            fail_silently=True,
        )
    except Exception:  # noqa: BLE001 S110
        pass
