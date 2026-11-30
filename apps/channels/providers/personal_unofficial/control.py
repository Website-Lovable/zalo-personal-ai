"""Lifecycle of a personal Zalo channel: QR login, emergency stop, resume, auto-stop.

Every state change is written to the AuditLog. The session string is never logged.
"""

from __future__ import annotations

import logging
from datetime import datetime

import django.dispatch
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from common.audit import log_action
from common.exceptions import FeatureDisabledError

from .adapter import LoginState, RestrictionDetected, get_adapter

logger = logging.getLogger(__name__)

#: Sent when a personal channel stops by itself. kwargs: channel, kind, detail.
personal_channel_auto_stopped = django.dispatch.Signal()


class PersonalChannelError(Exception):
    """User-facing problem (Vietnamese message, safe to show)."""


def _require_enabled():
    if not settings.ZALO_PERSONAL_UNOFFICIAL_ENABLED:
        raise FeatureDisabledError("ZALO_PERSONAL_UNOFFICIAL_ENABLED is off")


def _require_personal(channel):
    if not channel.is_personal:
        raise PersonalChannelError("Chỉ áp dụng cho kênh Zalo cá nhân.")


def _save_config(channel, **changes):
    config = dict(channel.config or {})
    for key, value in changes.items():
        if value is None:
            config.pop(key, None)
        else:
            config[key] = value
    channel.config = config


# --- QR login ------------------------------------------------------------------------------


def start_login(channel, user) -> dict:
    """Start a QR login. The owner scans it with the Zalo app on their own phone."""
    _require_enabled()
    _require_personal(channel)
    if not channel.risk_acknowledged:
        raise PersonalChannelError("Cần xác nhận rủi ro bằng văn bản trước khi đăng nhập.")
    if settings.ZALO_PERSONAL_EMERGENCY_STOP:
        raise PersonalChannelError("Toàn hệ thống đang dừng khẩn cấp kênh Zalo cá nhân.")
    challenge = get_adapter().start_login(channel)
    _save_config(
        channel,
        pending_login={
            "login_id": challenge.login_id,
            "expires_at": challenge.expires_at.isoformat(),
            "started_by": user.pk,
        },
    )
    channel.save(update_fields=["config", "updated_at"])
    log_action("channel.personal_login_started", obj=channel, user=user)
    return {
        "login_id": challenge.login_id,
        "qr_image": challenge.qr_image,
        "expires_at": challenge.expires_at,
    }


def poll_login(channel, user, login_id: str) -> dict:
    _require_enabled()
    _require_personal(channel)
    pending = (channel.config or {}).get("pending_login") or {}
    if not login_id or pending.get("login_id") != login_id:
        raise PersonalChannelError("Phiên đăng nhập không hợp lệ. Hãy tạo mã QR mới.")
    if datetime.fromisoformat(pending["expires_at"]) < timezone.now():
        _save_config(channel, pending_login=None)
        channel.save(update_fields=["config", "updated_at"])
        return {"state": LoginState.EXPIRED}
    status = get_adapter().login_status(channel, login_id)
    if status.state in (LoginState.EXPIRED, LoginState.FAILED):
        _save_config(channel, pending_login=None)
        channel.save(update_fields=["config", "updated_at"])
        log_action(
            "channel.personal_login_failed",
            obj=channel,
            user=user,
            changes={"state": status.state, "error": status.error[:200]},
        )
        return {"state": status.state}
    if status.state != LoginState.CONFIRMED:
        return {"state": status.state}
    _complete_login(channel, user, status)
    return {
        "state": LoginState.CONFIRMED,
        "account_id": status.account_id,
        "display_name": status.display_name,
    }


#: Auto-stop kinds after which the stored session can never work again: only a new QR
#: login helps, so "resume" would just stop the channel again a second later.
SESSION_GONE_KINDS = frozenset({"session_expired", "account_changed"})


def _complete_login(channel, user, status):
    """Attach the freshly scanned Zalo account to ``channel``.

    One Zalo account runs in one place only: Zalo keeps a single web session per account,
    so this login has already kicked any other channel holding the same account.
    - Same tenant: the fresh session goes to the channel that already has this account
      (the owner re-logged it in from another card); no second channel is connected.
    - Other tenant: whoever scanned the QR with the phone owns the account, so it moves
      here; the old channel is disconnected and its owners are told. Its stored history
      stays where it is.
    """
    from apps.channels.models import Channel

    clashes = list(
        Channel.objects.filter(
            channel_type=channel.channel_type,
            is_active=True,
            deleted_at__isnull=True,
            config__zalo_account_id=status.account_id,
        ).exclude(pk=channel.pk)
    )
    mine = next((c for c in clashes if c.tenant_id == channel.tenant_id), None)
    if mine is not None:
        get_adapter().logout(channel)
        _save_config(channel, pending_login=None)
        channel.save(update_fields=["config", "updated_at"])
        _attach_session(mine, user, status)
        log_action(
            "channel.personal_login_redirected",
            obj=channel,
            user=user,
            changes={"reason": "account_already_connected", "target_channel": mine.pk},
        )
        raise PersonalChannelError(
            f"Số Zalo này đã gắn với kênh “{mine.name}”. Hệ thống đã đăng nhập lại cho kênh "
            "đó, không cần kết nối thêm kênh mới."
        )
    for other in clashes:
        release(other, reason="moved_to_another_account")
    _attach_session(channel, user, status, moved_from=[c.pk for c in clashes])


def _attach_session(channel, user, status, *, moved_from=()):
    from apps.channels.models import Channel

    config = channel.config or {}
    previous = config.get("zalo_account_id")
    previous_mode = config.get("mode_before_stop")
    _save_config(
        channel,
        pending_login=None,
        zalo_account_id=status.account_id,
        zalo_display_name=status.display_name[:255],
        logged_in_by=user.pk,
        emergency_stop=None,
        auto_stopped=None,
        released=None,
        consecutive_failures=0,
        mode_before_stop=None,
    )
    if previous_mode:
        # A fresh login ends the stop that had switched the channel to "assist": give back
        # the mode the owner had chosen (logging in already requires the risk statement).
        channel.mode = previous_mode
    channel.session_data = status.session
    channel.status = Channel.Status.ACTIVE
    channel.last_error = ""
    channel.connected_at = timezone.now()
    channel.save()
    log_action(
        "channel.personal_logged_in",
        obj=channel,
        user=user,
        changes={
            "zalo_account_id": status.account_id,
            "display_name": status.display_name,
            "account_changed": bool(previous and previous != status.account_id),
            **({"moved_from_channels": list(moved_from)} if moved_from else {}),
        },
    )
    # Attach the listener now (a no-op when the sidecar already holds it under this key).
    from .tasks import ensure_personal_session

    transaction.on_commit(lambda: ensure_personal_session.delay(channel.pk))


def release(channel, *, reason: str):
    """Disconnect a channel whose Zalo account was just logged in elsewhere by its owner.

    The session is wiped (it is dead anyway: one web session per Zalo account) and the
    account id dropped, so the channel no longer claims that account. Stored conversations
    and contacts are left untouched.
    """
    from apps.channels.models import Channel, ChannelMode

    try:
        get_adapter().logout(channel)
    except Exception:  # noqa: BLE001 - best effort, the session is dead on Zalo's side
        logger.warning("Sidecar logout failed for released channel %s", channel.pk)
    display_name = (channel.config or {}).get("zalo_display_name", "")
    _save_config(
        channel,
        zalo_account_id=None,
        pending_login=None,
        consecutive_failures=0,
        mode_before_stop=None,
        released={"reason": reason, "at": timezone.now().isoformat(), "name": display_name},
    )
    channel.session_data = ""
    channel.status = Channel.Status.DISCONNECTED
    channel.mode = ChannelMode.ASSIST
    channel.last_error = "Số Zalo này đã được đăng nhập ở tài khoản khác, kênh đã ngắt kết nối."
    channel.save()
    log_action("channel.personal_released", obj=channel, changes={"reason": reason})
    logger.warning("Personal Zalo channel %s released: %s", channel.pk, reason)
    _notify_owners(
        channel,
        "released",
        message=(
            f"Số Zalo “{display_name or channel.name}” của kênh '{channel.name}' vừa được chủ "
            "số Zalo đăng nhập ở một tài khoản Zalo AI khác. Kênh này đã ngắt kết nối: AI "
            "không nhận và không trả lời tin của số Zalo này ở đây nữa. Nếu đây là nhầm lẫn, "
            "hãy quét lại mã QR ở kênh này."
        ),
    )
    return channel


def logout(channel, user):
    _require_personal(channel)
    if settings.ZALO_PERSONAL_UNOFFICIAL_ENABLED and channel.session_data:
        try:
            get_adapter().logout(channel)
        except Exception:  # noqa: BLE001 - best effort, the local session is wiped anyway
            logger.warning("Sidecar logout failed for channel %s", channel.pk)
    channel.session_data = ""
    channel.status = channel.Status.DISCONNECTED
    _save_config(channel, pending_login=None)
    channel.save()
    log_action("channel.personal_logged_out", obj=channel, user=user)
    return channel


# --- Emergency stop / resume ---------------------------------------------------------------


def emergency_stop(channel, user, reason: str = ""):
    """Stop all sending on this channel immediately. Any admin or owner may press it."""
    _require_personal(channel)
    from apps.channels.models import Channel, ChannelMode

    with transaction.atomic():
        locked = Channel.objects.select_for_update().get(pk=channel.pk)
        if locked.status != Channel.Status.PAUSED:
            _save_config(locked, mode_before_stop=locked.mode)
        _save_config(
            locked,
            emergency_stop={
                "by": user.pk if user else None,
                "at": timezone.now().isoformat(),
                "reason": reason[:500],
            },
        )
        locked.status = Channel.Status.PAUSED
        locked.mode = ChannelMode.ASSIST
        locked.save()
        log_action(
            "channel.personal_emergency_stop", obj=locked, user=user, changes={"reason": reason}
        )
    channel.refresh_from_db()
    return channel


def resume(channel, user, *, restriction_reviewed: bool = False):
    """Owner only. Clears a stop; after an auto-stop the owner must confirm they checked."""
    _require_enabled()
    _require_personal(channel)
    from apps.channels.models import Channel

    config = channel.config or {}
    if (config.get("auto_stopped") or {}).get("kind") in SESSION_GONE_KINDS:
        raise PersonalChannelError(
            "Phiên đăng nhập Zalo của kênh này đã hết hiệu lực (thường do số Zalo vừa đăng "
            "nhập ở nơi khác). Chạy lại không giúp được: hãy bấm “Quét mã QR đăng nhập lại”."
        )
    if config.get("auto_stopped") and not restriction_reviewed:
        raise PersonalChannelError(
            "Kênh tự dừng vì có dấu hiệu bị hạn chế. Hãy kiểm tra tài khoản Zalo trên điện "
            "thoại rồi xác nhận đã kiểm tra trước khi chạy lại."
        )
    if not channel.risk_acknowledged:
        raise PersonalChannelError("Cần xác nhận rủi ro bằng văn bản trước khi chạy lại.")
    if not channel.session_data:
        raise PersonalChannelError("Chưa đăng nhập. Hãy quét mã QR để đăng nhập lại.")
    if settings.ZALO_PERSONAL_EMERGENCY_STOP:
        raise PersonalChannelError("Toàn hệ thống đang dừng khẩn cấp kênh Zalo cá nhân.")
    previous_mode = config.get("mode_before_stop")
    _save_config(
        channel,
        emergency_stop=None,
        auto_stopped=None,
        consecutive_failures=0,
        mode_before_stop=None,
    )
    if previous_mode:
        channel.mode = previous_mode
    channel.status = Channel.Status.ACTIVE
    channel.last_error = ""
    channel.save()
    log_action(
        "channel.personal_resumed",
        obj=channel,
        user=user,
        changes={"restriction_reviewed": restriction_reviewed},
    )
    # Re-attach the session now instead of waiting for the next keep-alive tick.
    from .tasks import ensure_personal_session

    transaction.on_commit(lambda: ensure_personal_session.delay(channel.pk))
    return channel


# --- Auto-stop ------------------------------------------------------------------------------


def auto_stop(channel, kind: str, detail: str = ""):
    """Stop the channel because Zalo shows signs of restricting it, and tell the owner."""
    from apps.channels.models import Channel, ChannelMode

    current = Channel.objects.filter(pk=channel.pk).values("mode", "status", "config").first()
    if current and current["status"] not in (Channel.Status.RESTRICTED, Channel.Status.PAUSED):
        config = dict(current["config"] or {})
        config["mode_before_stop"] = current["mode"]
        Channel.objects.filter(pk=channel.pk).update(config=config)
    Channel.objects.filter(pk=channel.pk).update(
        status=Channel.Status.RESTRICTED,
        mode=ChannelMode.ASSIST,
        last_error=f"Tự dừng: {kind}"[:500],
        updated_at=timezone.now(),
    )
    channel.refresh_from_db()
    _save_config(
        channel,
        auto_stopped={"kind": kind, "detail": detail[:500], "at": timezone.now().isoformat()},
    )
    Channel.objects.filter(pk=channel.pk).update(config=channel.config)
    log_action(
        "channel.personal_auto_stopped", obj=channel, changes={"kind": kind, "detail": detail}
    )
    logger.warning("Personal Zalo channel %s auto-stopped: %s", channel.pk, kind)
    personal_channel_auto_stopped.send(sender=Channel, channel=channel, kind=kind, detail=detail)
    _notify_owners(channel, kind)
    return channel


def _notify_owners(channel, kind: str, message: str = ""):
    from apps.accounts.models import User

    emails = list(
        User.objects.filter(tenant=channel.tenant, role="owner", is_active=True)
        .exclude(email="")
        .values_list("email", flat=True)
    )
    if not emails:
        return
    try:
        send_mail(
            subject=f"[Zalo AI] Kênh '{channel.name}' "
            + ("đã ngắt kết nối" if kind == "released" else "đã tự dừng"),
            message=message
            or (
                f"Kênh Zalo cá nhân '{channel.name}' đã tự dừng gửi tin vì phát hiện dấu hiệu "
                f"bị hạn chế ({kind}). Trợ lý đã chuyển sang chế độ soạn sẵn, không gửi tự "
                "động. Hãy kiểm tra tài khoản Zalo trên điện thoại, sau đó vào ứng dụng để "
                "chạy lại nếu mọi thứ bình thường."
            ),
            from_email=None,
            recipient_list=emails,
            fail_silently=True,
        )
    except Exception:  # noqa: BLE001 - notification is best effort
        logger.warning("Could not email owners about channel %s", channel.pk)


def record_send_failure(channel, error: str):
    """Count consecutive failed sends; too many in a row is treated as a restriction sign."""
    from apps.channels.models import Channel

    with transaction.atomic():
        locked = Channel.objects.select_for_update().get(pk=channel.pk)
        failures = int((locked.config or {}).get("consecutive_failures", 0)) + 1
        _save_config(locked, consecutive_failures=failures)
        locked.save(update_fields=["config", "updated_at"])
    log_action(
        "channel.personal_send_failed",
        obj=channel,
        changes={"error": error[:200], "consecutive_failures": failures},
    )
    if failures >= settings.ZALO_PERSONAL_MAX_CONSECUTIVE_FAILURES:
        auto_stop(channel, "too_many_failures", error)
        return True
    return False


def record_send_success(channel):
    if (channel.config or {}).get("consecutive_failures"):
        from apps.channels.models import Channel

        _save_config(channel, consecutive_failures=0)
        Channel.objects.filter(pk=channel.pk).update(config=channel.config)


def handle_restriction(channel, exc: RestrictionDetected):
    return auto_stop(channel, exc.kind, exc.detail)


def handle_session_update(channel, *, account_id: str, session: str):
    """The sidecar refreshed the session cookies; store them (encrypted)."""
    known = (channel.config or {}).get("zalo_account_id")
    if known and account_id and account_id != known:
        auto_stop(channel, "account_changed", "session belongs to another Zalo account")
        return
    if session:
        channel.session_data = session
        channel.save(update_fields=["session_data", "updated_at"])
        log_action("channel.personal_session_refreshed", obj=channel)


# --- Keep-alive / reconnect -----------------------------------------------------------------
#
# The sidecar keeps live sessions in memory only. Before this, nothing re-attached a session
# after the sidecar (or Docker, or the computer) restarted: the channel still showed
# "active", but no listener was running, so no message arrived and the AI never answered.


def keep_session(channel) -> str:
    """Re-attach the stored session of an active channel if the sidecar lost it.

    Returns ``live`` | ``restored`` | ``unsupported`` | ``skipped`` | ``unreachable`` |
    ``stopped`` (the stored session no longer works: the channel stopped itself).
    Never starts a QR login and never resumes a stopped or paused channel.
    """
    from apps.channels.models import Channel

    from .adapter import SidecarError

    if not settings.ZALO_PERSONAL_UNOFFICIAL_ENABLED or settings.ZALO_PERSONAL_EMERGENCY_STOP:
        return "skipped"
    config = channel.config or {}
    if (
        not channel.is_personal
        or not channel.is_active
        or channel.status != Channel.Status.ACTIVE
        or config.get("emergency_stop")
        or config.get("auto_stopped")
        or not channel.risk_acknowledged
        or not channel.session_data
    ):
        return "skipped"
    try:
        result = get_adapter().ensure_session(channel)
    except RestrictionDetected as exc:
        handle_restriction(channel, exc)
        return "stopped"
    except SidecarError as exc:
        logger.warning("Keep-alive for personal channel %s: %s", channel.pk, exc)
        return "unreachable"
    if result == "restored":
        log_action("channel.personal_session_restored", obj=channel)
        logger.info("Personal Zalo channel %s: session re-attached", channel.pk)
    return result


def handle_disconnect(channel, detail: str = "") -> bool:
    """The connection to Zalo dropped (not a kick). Reconnect instead of stopping.

    Returns True when a reconnect was scheduled, False when the channel stopped itself
    (auto-reconnect off, or too many drops within an hour: treated as a restriction sign).
    """
    from apps.channels.models import Channel

    limit = settings.ZALO_PERSONAL_MAX_RECONNECTS_PER_HOUR
    if not settings.ZALO_PERSONAL_AUTO_RECONNECT or limit <= 0:
        auto_stop(channel, "disconnected", detail)
        return False
    now = timezone.now()
    with transaction.atomic():
        locked = Channel.objects.select_for_update().get(pk=channel.pk)
        recent = []
        for stamp in (locked.config or {}).get("reconnects") or []:
            try:
                when = datetime.fromisoformat(stamp)
            except (TypeError, ValueError):
                continue
            if (now - when).total_seconds() < 3600:
                recent.append(stamp)
        if len(recent) >= limit:
            flapping = True
        else:
            flapping = False
            recent.append(now.isoformat())
            _save_config(locked, reconnects=recent)
            locked.save(update_fields=["config", "updated_at"])
    if flapping:
        auto_stop(channel, "disconnected", f"{detail}; {limit} reconnects within an hour")
        return False
    log_action(
        "channel.personal_disconnected",
        obj=channel,
        changes={"detail": detail[:200], "reconnects_last_hour": len(recent)},
    )
    from .tasks import ensure_personal_session

    transaction.on_commit(lambda: ensure_personal_session.apply_async((channel.pk,), countdown=5))
    return True
