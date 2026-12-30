"""Sức khỏe hệ thống (V6.0 GĐ4): one page that answers "is anything broken right now?".

Every block has a level: ``ok`` (green), ``warn`` (yellow, look when you can), ``bad`` (red,
customers are not being answered) or ``off`` (not used). Tenant blocks only read the
tenant's own rows; the platform blocks (sidecar, machines, backup, worker) describe the
shared service and show their technical details to platform staff only.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import Max
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.channels.identity import channel_identity, running_elsewhere

logger = logging.getLogger(__name__)

LEVELS = ("off", "ok", "warn", "bad")
SILENT_HOURS = 48  # an active channel with no message in this long gets a yellow note
BACKUP_WARN_HOURS = 26  # daily backup + slack
BACKUP_BAD_HOURS = 72
WORKER_BAD_SECONDS = 5 * 60


def worst(levels) -> str:
    levels = [lv for lv in levels if lv in LEVELS]
    return max(levels, key=LEVELS.index) if levels else "ok"


def _iso(dt):
    return dt.isoformat() if dt else None


# --- Channels ------------------------------------------------------------------------------


#: The Kênh Zalo page reads the same health rows as Sức khỏe and re-renders on every
#: channel event, so one probe per channel is cached briefly instead of asked again.
SESSION_PROBE_CACHE_SECONDS = 15


def _session_live(channel) -> bool | None:
    """True/False from the sidecar; None when it cannot be asked (off, standby, down)."""
    key = f"ops:health:session:{channel.pk}"
    cached = cache.get(key)
    if cached is not None:
        return cached["live"]
    live = _probe_session(channel)
    cache.set(key, {"live": live}, SESSION_PROBE_CACHE_SECONDS)
    return live


def _probe_session(channel) -> bool | None:
    try:  # the personal package is optional and must stay removable (CLAUDE.md rule 2)
        from apps.channels.providers.personal_unofficial.adapter import SidecarError, get_adapter
    except ImportError:
        return None

    adapter = get_adapter()
    probe = getattr(adapter, "session_live", None)
    if probe is None:
        return None
    try:
        return bool(probe(channel))
    except SidecarError:
        return None
    except Exception:  # noqa: BLE001 - a health probe must never break the page
        logger.warning("health: session probe failed for channel %s", channel.pk, exc_info=True)
        return None


def channel_rows(tenant, probe_sidecar: bool = True) -> list[dict]:
    from apps.channels.models import Channel
    from apps.conversations.models import Message
    from common import cluster

    channels = list(Channel.objects.for_tenant(tenant).alive().order_by("id"))
    since = timezone.now() - timedelta(days=60)
    last_in = dict(
        Message.objects.filter(tenant=tenant, direction="inbound", created_at__gte=since)
        .values_list("conversation__channel_id")
        .annotate(last=Max("created_at"))
        .values_list("conversation__channel_id", "last")
    )
    can_probe = (
        probe_sidecar
        and settings.ZALO_PERSONAL_UNOFFICIAL_ENABLED
        and not settings.ZALO_PERSONAL_EMERGENCY_STOP
        and cluster.is_leader()
    )
    now = timezone.now()
    rows = []
    for ch in channels:
        config = ch.config or {}
        last = last_in.get(ch.pk)
        row = {
            "id": ch.pk,
            "name": ch.name,
            "identity": channel_identity(ch),
            "channel_type": ch.channel_type,
            "status": ch.status,
            "mode": ch.mode,
            "last_inbound_at": _iso(last),
            "session_live": None,
            "level": "ok",
            "problem": "",
            "fix": "",
            "fix_href": "",
            "since": None,
            "down_reason": None,
            "_channel": ch,
        }
        if not ch.is_active:
            row.update(level="off", problem="Kênh đã tắt.")
        elif ch.status == Channel.Status.RESTRICTED:
            stopped = config.get("auto_stopped") or {}
            at = parse_datetime(stopped["at"]) if stopped.get("at") else ch.updated_at
            row.update(
                level="bad",
                problem="Kênh bị hạn chế hoặc tự dừng"
                + (f" ({stopped['kind']})" if stopped.get("kind") else "")
                + ". AI không trả lời trên kênh này.",
                fix="Mở kênh, đọc lý do, bấm “Bật lại” khi đã kiểm tra tài khoản Zalo.",
                fix_href="#/channels",
                since=_iso(at),
                down_reason="restricted",
            )
        elif ch.status == Channel.Status.DISCONNECTED:
            row.update(
                level="bad",
                problem="Kênh chưa kết nối hoặc đã mất kết nối với Zalo.",
                fix="Bấm “Kết nối” và quét lại mã QR bằng Zalo trên điện thoại.",
                fix_href=f"#/channels/{ch.pk}/connect",
                since=_iso(last or ch.updated_at),
                down_reason="disconnected",
            )
        elif ch.status == Channel.Status.PAUSED:
            row.update(
                level="warn",
                problem="Kênh đang tạm dừng: AI không tự trả lời.",
                fix="Bật lại kênh khi muốn AI trả lời.",
                fix_href="#/channels",
                down_reason="paused",
            )
        if ch.is_personal and ch.status == Channel.Status.ACTIVE and ch.is_active and can_probe:
            live = _session_live(ch)
            row["session_live"] = live
            if live is False:
                row.update(
                    level="bad",
                    problem="Mất phiên đăng nhập Zalo: kênh không nhận được tin nào.",
                    fix="Bấm “Kết nối” và quét lại mã QR.",
                    fix_href=f"#/channels/{ch.pk}/connect",
                    since=_iso(last),
                    down_reason="session_lost",
                )
        if row["level"] == "ok" and ch.status == Channel.Status.ACTIVE and ch.connected_at is None:
            # Marked active but Zalo never actually connected: "Hoạt động" would be a lie.
            row.update(
                level="warn",
                problem="Kênh chưa kết nối với Zalo lần nào, nên chưa nhận được tin của khách.",
                fix="Bấm “Kết nối” và làm nốt các bước.",
                fix_href=f"#/channels/{ch.pk}/connect",
                down_reason="never_connected",
            )
        if row["level"] == "ok" and ch.status == Channel.Status.ACTIVE:
            if last is None or now - last > timedelta(hours=SILENT_HOURS):
                row.update(
                    level="warn",
                    problem=f"Không có tin nhắn đến trong {SILENT_HOURS} giờ qua. "
                    "Nếu khách vẫn nhắn mà không thấy ở đây, hãy kết nối lại kênh.",
                    fix_href=f"#/channels/{ch.pk}/connect" if ch.is_personal else "#/channels",
                    fix="Kiểm tra kết nối",
                )
        row["headline"], row["headline_kind"] = _headline(row)
        rows.append(row)
    for row in rows:
        # "Scan the QR again" would be harmful advice: it kicks the channel that works.
        other = running_elsewhere(row["_channel"], channels)
        if other and row["level"] != "ok":
            row.update(
                problem=f"Nick Zalo của kênh này đang chạy ở kênh “{other.name}”. "
                "Một nick chỉ chạy được trên một kênh: xóa kênh thừa này, đừng quét lại mã QR.",
                fix="Mở trang Kênh Zalo",
                fix_href="#/channels",
            )
    return rows


# One short phrase for the status chip. The Kênh Zalo page shows this instead of the raw
# stored status, so a channel can never read "Hoạt động" here and "Có sự cố" on Sức khỏe.
_HEADLINES = {
    "restricted": ("Bị hạn chế / đã dừng", "danger"),
    "disconnected": ("Chưa kết nối", "danger"),
    "session_lost": ("Mất phiên đăng nhập Zalo", "danger"),
    "never_connected": ("Chưa kết nối", "warn"),
    "paused": ("Tạm dừng", "warn"),
}


def _headline(row: dict) -> tuple[str, str]:
    if row["level"] == "off":
        return "Đã tắt", ""
    if row["down_reason"] in _HEADLINES:
        return _HEADLINES[row["down_reason"]]
    if row["level"] == "bad":
        return "Có sự cố", "danger"
    if row["level"] == "warn":
        return "Hoạt động · cần xem", "warn"
    return "Hoạt động", "ok"


# --- Failed sends ----------------------------------------------------------------------------


def failures(tenant, hours: int = 24) -> dict:
    from apps.ai_engine.models import AIReplyLog

    since = timezone.now() - timedelta(hours=hours)
    qs = AIReplyLog.objects.filter(tenant=tenant, created_at__gte=since)
    failed = qs.filter(outcome=AIReplyLog.Outcome.FAILED)
    retry = qs.filter(outcome=AIReplyLog.Outcome.RETRY_SCHEDULED).count()
    items = [
        {
            "conversation_id": r.conversation_id,
            "contact": r.conversation.contact.display_name,
            "error": _plain_error(r.error, r.reasons),
            "at": _iso(r.created_at),
        }
        for r in failed.select_related("conversation__contact").order_by("-created_at")[:20]
    ]
    count = failed.count()
    level = "ok" if not count and not retry else ("bad" if count >= 5 else "warn")
    return {"hours": hours, "failed": count, "retrying": retry, "items": items, "level": level}


def _plain_error(error: str, reasons) -> str:
    text = (error or "").lower()
    codes = " ".join(reasons or []).lower()
    if "send_failed" in codes or "send" in text:
        return "Gửi tin qua Zalo không thành công"
    if "llm" in codes or "anthropic" in text or "overloaded" in text or "timeout" in text:
        return "Không gọi được mô hình AI (quá tải hoặc hết thời gian chờ)"
    if "internal_error" in codes:
        return "Lỗi nội bộ khi xử lý tin"
    return "Lỗi khi xử lý tin"


# --- Platform blocks ----------------------------------------------------------------------


def sidecar() -> dict:
    """Personal-Zalo connector (sidecar) reachability, cached 30 s."""
    if not settings.ZALO_PERSONAL_UNOFFICIAL_ENABLED:
        return {"level": "off", "reachable": None, "sessions": None, "active": None}
    cached = cache.get("ops:health:sidecar")
    if cached is not None:
        return cached
    import httpx

    result = {"level": "bad", "reachable": False, "sessions": None, "active": None}
    base = settings.ZALO_PERSONAL_SIDECAR_URL.rstrip("/")
    try:
        response = httpx.get(f"{base}/healthz", timeout=3)
        data = response.json() if response.status_code == 200 else {}
        if data.get("ok"):
            result = {
                "level": "ok",
                "reachable": True,
                "sessions": int(data.get("sessions") or 0),
                "active": bool(data.get("active", True)),
            }
    except (httpx.HTTPError, ValueError):
        pass
    cache.set("ops:health:sidecar", result, 30)
    return result


def machines() -> dict:
    from common import cluster
    from common.observability import heartbeat_age_seconds

    age = heartbeat_age_seconds()
    worker_level = "bad" if age is None or age > WORKER_BAD_SECONDS else "ok"
    data = {
        "cluster": cluster.enabled(),
        "node": cluster.node_name(),
        # False when nobody set CLUSTER_NODE_NAME, so the "name" is really a container id.
        "node_named": bool(settings.CLUSTER_NODE_NAME_SET),
        "worker_seconds": None if age is None else int(age),
        "worker_level": worker_level,
    }
    if cluster.enabled():
        try:
            leader = cluster.current_leader()
        except Exception:  # noqa: BLE001
            leader = {"holder": "", "seconds_left": 0}
        data["leader"] = leader["holder"]
        data["is_leader"] = leader["holder"] == cluster.node_name() and leader["seconds_left"] > 0
        data["standby_note"] = "Máy dự phòng chỉ tự nhận việc khi máy chính ngừng phục vụ."
        level = worker_level if leader["holder"] else "bad"
    else:
        data["leader"] = cluster.node_name()
        data["is_leader"] = True
        data["standby_note"] = (
            "Đang chạy một máy. Máy dự phòng chưa được bật (chế độ hai máy đang tắt)."
        )
        level = worker_level
    data["level"] = level
    return data


def backup() -> dict:
    from .models import SystemHeartbeat

    beat = SystemHeartbeat.objects.filter(name="backup").first()
    if beat is None:
        return {
            "level": "warn",
            "at": None,
            "hours": None,
            "ok": None,
            "detail": {},
            "note": "Chưa ghi nhận bản sao lưu nào.",
        }
    hours = (timezone.now() - beat.at).total_seconds() / 3600
    if not beat.ok or hours > BACKUP_BAD_HOURS:
        level = "bad"
    elif hours > BACKUP_WARN_HOURS:
        level = "warn"
    else:
        level = "ok"
    return {
        "level": level,
        "at": _iso(beat.at),
        "hours": round(hours, 1),
        "ok": beat.ok,
        "detail": beat.detail or {},
        "note": "" if beat.ok else "Lần sao lưu gần nhất bị lỗi.",
    }


def report(tenant, *, staff: bool) -> dict:
    channels = channel_rows(tenant)
    fails = failures(tenant)
    side = sidecar()
    has_personal = any(r["channel_type"] == "zalo_personal" for r in channels)
    if not has_personal and side["level"] != "off":
        side = {**side, "level": "ok" if side["level"] == "ok" else "warn"}
    mach = machines()
    back = backup()
    platform = [side["level"] if has_personal else "ok", mach["level"]]
    if staff:
        # A late backup is the platform's own job; a customer can do nothing about it and their
        # service still works, so it must not turn their page yellow or red.
        platform.append(back["level"])
    platform_level = worst(platform)
    blocks = {
        "channels": {
            "level": worst(r["level"] for r in channels) if channels else "warn",
            "items": [{k: v for k, v in r.items() if not k.startswith("_")} for r in channels],
        },
        "failures": fails,
        "sidecar": side,
        "machines": mach if staff else {"level": mach["level"]},
        "backup": back
        if staff
        else {"level": back["level"], "at": back["at"], "hours": back["hours"]},
    }
    from .models import UrgentAlert

    recent = [
        {
            "id": a.pk,
            "kind": a.kind,
            "title": a.title,
            "href": a.href,
            "at": _iso(a.created_at),
            "zalo_status": a.zalo_status,
        }
        for a in UrgentAlert.objects.for_tenant(tenant).order_by("-created_at")[:10]
    ]
    return {
        "level": worst([blocks["channels"]["level"], fails["level"], platform_level]),
        "checked_at": _iso(timezone.now()),
        "staff": staff,
        **blocks,
        "platform_level": platform_level,
        "alerts": recent,
    }
