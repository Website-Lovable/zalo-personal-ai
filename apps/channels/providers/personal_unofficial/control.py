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

SIDECAR_DOWN_ALERT_KEY = "zalo-personal:sidecar-down-alert"

#: Sent when a personal channel stops by itself. kwargs: channel, kind, detail.
personal_channel_auto_stopped = django.dispatch.Signal()


class PersonalChannelError(Exception):
    """User-facing problem (Vietnamese message, safe to show)."""


def _require_enabled():
    if not settings.ZALO_PERSONAL_UNOFFICIAL_ENABLED:
        raise FeatureDisabledError("ZALO_PERSONAL_UNOFFICIAL_ENABLED is off")


def _require_active_machine():
    """Two-machine mode: a QR login or resume opened on the standby machine would create a
    second Zalo session there. Only the active machine may do it."""
    from common import cluster

    if not cluster.is_leader():
        raise PersonalChannelError(
            "Máy này đang ở chế độ dự phòng. Hãy mở ứng dụng qua địa chỉ chính "
            "(appzalo.aitangtoc.com) rồi thử lại."
        )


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


def _stopped_mode(mode: str) -> str:
    """Mode of a channel that stops: drafts only, or still off when the owner switched AI off."""
    from apps.channels.models import ChannelMode

    return ChannelMode.OFF if mode == ChannelMode.OFF else ChannelMode.ASSIST


# --- QR login ------------------------------------------------------------------------------


def start_login(channel, user) -> dict:
    """Start a QR login. The owner scans it with the Zalo app on their own phone."""
    _require_enabled()
    _require_active_machine()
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


#: Auto-stop kinds after which the stored session cannot work again: only a new QR login
#: brings the channel back. Such a channel no longer "holds" its Zalo account.
DEAD_SESSION_KINDS = frozenset({"session_expired", "kicked", "account_changed"})
#: Auto-stop kinds caused by the session, not by a restriction sign. A new QR login by the
#: owner is a fresh check, so the channel goes back to the mode it had before the stop.
SESSION_STOP_KINDS = DEAD_SESSION_KINDS | {"disconnected"}


def _session_is_dead(channel) -> bool:
    from apps.channels.models import Channel

    if not channel.session_data or channel.status == Channel.Status.DISCONNECTED:
        return True
    stopped = (channel.config or {}).get("auto_stopped") or {}
    return channel.status == Channel.Status.RESTRICTED and stopped.get("kind") in (
        DEAD_SESSION_KINDS
    )


def _release_account(holder, user, account_id: str):
    """The account moved to another channel: drop this channel's dead session and claim."""
    from apps.channels.models import Channel

    # ``released_account_id`` lets the UI say which channel took the account over.
    _save_config(holder, zalo_account_id=None, pending_login=None, released_account_id=account_id)
    holder.session_data = ""
    holder.status = Channel.Status.DISCONNECTED
    holder.save()
    log_action(
        "channel.personal_account_released",
        obj=holder,
        user=user,
        changes={"zalo_account_id": account_id, "reason": "logged_in_on_another_channel"},
    )


def _complete_login(channel, user, status):
    from apps.channels.models import Channel

    holders = list(
        Channel.objects.filter(
            channel_type=channel.channel_type,
            is_active=True,
            config__zalo_account_id=status.account_id,
        ).exclude(pk=channel.pk)
    )
    blocking = [other for other in holders if not _session_is_dead(other)]
    if blocking:
        get_adapter().logout(channel)
        _save_config(channel, pending_login=None)
        channel.save(update_fields=["config", "updated_at"])
        log_action(
            "channel.personal_login_rejected",
            obj=channel,
            user=user,
            changes={"reason": "account_already_connected"},
        )
        same_tenant = [other for other in blocking if other.tenant_id == channel.tenant_id]
        if same_tenant:
            raise PersonalChannelError(
                f"Tài khoản Zalo này đang chạy ở kênh “{same_tenant[0].name}”. Hãy xóa hoặc "
                "đăng xuất kênh đó trước, rồi quét lại mã QR ở đây."
            )
        raise PersonalChannelError(
            "Tài khoản Zalo này đang chạy ở một tài khoản Zalova khác. Hãy xóa hoặc đăng "
            "xuất kênh Zalo đó ở tài khoản kia trước, rồi quét lại mã QR ở đây."
        )
    # Channels whose session is dead (expired, kicked, logged out) do not keep the account.
    for holder in holders:
        _release_account(holder, user, status.account_id)
    previous = (channel.config or {}).get("zalo_account_id")
    stopped = (channel.config or {}).get("auto_stopped") or {}
    restore_mode = (channel.config or {}).get("mode_before_stop")
    if stopped and stopped.get("kind") not in SESSION_STOP_KINDS:
        restore_mode = None  # a real restriction sign: stay in assist, owner switches back
    if previous and previous != status.account_id:
        restore_mode = None  # another account: start from the safe default
    if (channel.config or {}).get("emergency_stop"):
        restore_mode = None  # the emergency stop is lifted only by "resume"
    _save_config(
        channel,
        pending_login=None,
        zalo_account_id=status.account_id,
        zalo_display_name=status.display_name[:255],
        logged_in_by=user.pk,
        emergency_stop=None,
        auto_stopped=None,
        consecutive_failures=0,
        mode_before_stop=None,
        released_account_id=None,
    )
    if restore_mode:
        channel.mode = restore_mode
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
            "mode_restored": restore_mode or "",
        },
    )


def logout(channel, user):
    _require_personal(channel)
    # Always ask the sidecar: a channel deleted mid-QR-login has no session_data yet but a
    # live sidecar session that would otherwise keep running (02/12 orphan after tenant delete).
    if settings.ZALO_PERSONAL_UNOFFICIAL_ENABLED:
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
    from apps.channels.models import Channel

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
        locked.mode = _stopped_mode(locked.mode)
        locked.save()
        log_action(
            "channel.personal_emergency_stop", obj=locked, user=user, changes={"reason": reason}
        )
    channel.refresh_from_db()
    return channel


def resume(channel, user, *, restriction_reviewed: bool = False):
    """Owner only. Clears a stop; after an auto-stop the owner must confirm they checked."""
    _require_enabled()
    _require_active_machine()
    _require_personal(channel)
    from apps.channels.models import Channel

    config = channel.config or {}
    stopped_kind = (config.get("auto_stopped") or {}).get("kind")
    if stopped_kind == "session_expired":
        # Retrying cookies that Zalo already invalidated only stops the channel again.
        raise PersonalChannelError(
            "Phiên đăng nhập Zalo của kênh này đã hết hiệu lực (Zalo đã đăng xuất, thường do "
            "số này mở Zalo Web/PC ở nơi khác). Hãy bấm “Quét lại mã QR” để đăng nhập lại."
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
    from apps.channels.models import Channel

    current = Channel.objects.filter(pk=channel.pk).values("mode", "status", "config").first()
    if current and current["status"] not in (Channel.Status.RESTRICTED, Channel.Status.PAUSED):
        config = dict(current["config"] or {})
        config["mode_before_stop"] = current["mode"]
        Channel.objects.filter(pk=channel.pk).update(config=config)
    Channel.objects.filter(pk=channel.pk).update(
        status=Channel.Status.RESTRICTED,
        mode=_stopped_mode(current["mode"] if current else channel.mode),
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


def _notify_owners(channel, kind: str):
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
            subject=f"[{settings.PRODUCT_NAME}] Kênh '{channel.name}' đã tự dừng",
            message=(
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
        # The sidecar container is down: every personal channel is deaf until it is back.
        # Loud once per 30 min (not every beat) so the operator notices without log spam.
        from django.core.cache import cache

        level = logging.ERROR if cache.add(SIDECAR_DOWN_ALERT_KEY, 1, 30 * 60) else logging.WARNING
        logger.log(
            level,
            "Keep-alive for personal channel %s: sidecar unreachable (%s). Start it with "
            "`docker compose --profile personal up -d zalo-personal`.",
            channel.pk,
            exc,
        )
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
