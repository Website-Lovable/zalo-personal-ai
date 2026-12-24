"""Speak/silent decision and bookkeeping for Nhóm Zalo (Day-1 MVP).

The full 5-step ladder in the plan (hard rules -> mention/quote -> Haiku classify -> wait
15 min -> speech budget) is built up over several days; Day 1 ships steps 1-2 and the
per-group budget, which already cover "only speak when directly asked, never spam".
"""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import GroupMessage, GroupReplyDraft, GroupStatus, ZaloGroup

#: Số nhóm đang chạy tối đa theo gói (mục "Thương mại hóa" của phương án); ``None`` = không
#: giới hạn. Một tenant không có trong bảng (dữ liệu cũ, gói lạ) coi như Basic.
PLAN_MAX_ACTIVE_GROUPS = {"basic": 1, "pro": 5, "enterprise": None}


def max_active_groups(tenant) -> int | None:
    return PLAN_MAX_ACTIVE_GROUPS.get(tenant.subscription_tier, 1)


#: ``GroupMessage.idempotency_key`` prefix of a reply this app sent (vs. Zalo's echo of it).
APP_SENT_PREFIX = "zalogroup-out:"

#: Speech-budget reasons: the message was a direct ask, so it still gets a draft (held with the
#: reason shown) instead of vanishing without a trace.
RATE_REASONS = ("rate_hour", "rate_day")


class SendNotAllowed(Exception):
    """Human-readable (Vietnamese) reason a draft could not go out just now."""


class SyncFailed(Exception):
    """Human-readable (Vietnamese) reason the owner's group list could not be synced."""


#: Vì sao Zalo không cho đọc danh sách nhóm, nói bằng tiếng Việt cho chủ kênh hiểu và biết làm
#: gì tiếp. Trước đây ``RestrictionDetected`` lọt thẳng ra ngoài view và giao diện nhận về
#: trang lỗi 500 dạng HTML (báo đỏ "Server Error (500)", 24/12/2026).
RESTRICTION_MESSAGES = {
    "session_expired": (
        "Phiên đăng nhập Zalo của kênh này đã hết hiệu lực (thường do số này mở Zalo Web/PC ở "
        "nơi khác). Hãy vào mục Kênh Zalo và bấm “Quét lại mã QR” để đăng nhập lại."
    ),
    "account_changed": (
        "Phiên đang đăng nhập thuộc một tài khoản Zalo khác. Hãy quét lại mã QR bằng đúng số "
        "Zalo của kênh này."
    ),
    "login_failed": "Đăng nhập Zalo không thành công. Hãy quét lại mã QR.",
    "blocked": (
        "Zalo đang chặn tài khoản này. Kênh đã tự dừng — hãy kiểm tra tài khoản Zalo trên điện "
        "thoại trước khi chạy lại."
    ),
    "warning": (
        "Zalo đang cảnh báo tài khoản này. Kênh đã tự dừng — hãy kiểm tra tài khoản Zalo trên "
        "điện thoại trước khi chạy lại."
    ),
    "too_many_failures": (
        "Kênh lỗi nhiều lần liên tiếp nên đã tự dừng. Hãy kiểm tra tài khoản Zalo rồi chạy lại."
    ),
}


def get_or_create_group(channel, zalo_group_id: str, name: str = "") -> ZaloGroup:
    group, created = ZaloGroup.objects.get_or_create(
        tenant=channel.tenant,
        channel=channel,
        zalo_group_id=zalo_group_id,
        defaults={"name": name[:255], "data_origin": channel.data_origin},
    )
    if not created and name and group.name != name:
        group.name = name[:255]
        group.save(update_fields=["name", "updated_at"])
    return group


def mark_removed(channel, zalo_group_id: str) -> ZaloGroup | None:
    """The assistant was removed/kicked from the group: stop everything for it at once."""
    group = ZaloGroup.objects.filter(
        tenant=channel.tenant, channel=channel, zalo_group_id=zalo_group_id
    ).first()
    if group is None:
        return None
    group.status = GroupStatus.REMOVED
    group.removed_at = timezone.now()
    group.save(update_fields=["status", "removed_at", "updated_at"])
    return group


class SpeakDecision:
    def __init__(self, should_reply: bool, reason: str):
        self.should_reply = should_reply
        self.reason = reason


def decide(group: ZaloGroup, message: GroupMessage, now=None) -> SpeakDecision:
    """Step 1-2 of the ladder: hard rules, then the only two "clear signal" triggers.

    Everything else (plain chatter, chat between members, a mention of someone else) stays
    silent at this stage; richer classification comes in Day 2+.
    """
    now = now or timezone.now()
    if not group.is_active:
        return SpeakDecision(False, "group_not_active")
    if message.direction != GroupMessage.Direction.INBOUND:
        return SpeakDecision(False, "own_message")
    if not (message.mentions_me or message.replies_to_me):
        return SpeakDecision(False, "no_direct_signal")

    # Count only replies the assistant itself sent: Zalo echoes every one back as an outbound
    # event, and counting both halves made 2 replies look like 4 (the budget ran out early).
    sent_by_app = GroupMessage.objects.filter(
        group=group,
        direction=GroupMessage.Direction.OUTBOUND,
        idempotency_key__startswith=APP_SENT_PREFIX,
    )
    hour_ago = now - timedelta(hours=1)
    today_local = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    sent_hour = sent_by_app.filter(created_at__gte=hour_ago).count()
    if group.max_replies_per_hour and sent_hour >= group.max_replies_per_hour:
        return SpeakDecision(False, "rate_hour")
    sent_day = sent_by_app.filter(created_at__gte=today_local).count()
    if group.max_replies_per_day and sent_day >= group.max_replies_per_day:
        return SpeakDecision(False, "rate_day")
    return SpeakDecision(True, "mentioned" if message.mentions_me else "quoted")


def sync_groups(channel) -> list[ZaloGroup]:
    """Pull the owner's current group list from Zalo itself and create/update rows for it.

    Unlike ``get_or_create_group`` (called from the inbound webhook), this surfaces groups the
    account is already in even before any message has arrived from them, so a newly-connected
    account's groups show up on the "Nhóm Zalo" page right away.
    """
    try:
        from apps.channels.providers.personal_unofficial import control
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            SidecarError,
            get_adapter,
        )
    except ImportError:  # Phase 2b not installed
        raise SyncFailed("Kênh Zalo cá nhân chưa được cài đặt.") from None

    try:
        remote_groups = get_adapter().list_groups(channel)
    except RestrictionDetected as exc:
        # Zalo từ chối đọc danh sách nhóm (hay gặp nhất: phiên đăng nhập hết hiệu lực). Dừng
        # kênh như mọi đường đi khác gặp hạn chế, rồi trả lý do bằng tiếng Việt thay vì để
        # ngoại lệ lọt ra thành trang lỗi 500.
        control.handle_restriction(channel, exc)
        raise SyncFailed(
            RESTRICTION_MESSAGES.get(exc.kind)
            or f"Zalo đang hạn chế tài khoản này ({exc.kind}). Kênh đã tự dừng."
        ) from exc
    except SidecarError as exc:
        raise SyncFailed(f"Không đồng bộ được danh sách nhóm: {exc}") from exc

    groups = []
    for remote in remote_groups:
        group_id = str(remote.get("group_id") or "")
        if not group_id:
            continue
        name = str(remote.get("name") or "")
        if (
            name
            and ZaloGroup.objects.filter(tenant=channel.tenant, name=name, channel__is_active=True)
            .exclude(channel=channel)
            .exists()
        ):
            continue
        group = get_or_create_group(channel, group_id, name)
        member_count = remote.get("member_count")
        if isinstance(member_count, int) and group.member_count != member_count:
            group.member_count = member_count
            group.save(update_fields=["member_count", "updated_at"])
        groups.append(group)
    return groups


def sync_allowlist(channel) -> None:
    """Push the channel's currently-active group ids down to the sidecar.

    Best effort: a failure here never blocks the API call that triggered it (enabling or
    disabling a group). The sidecar only ever forwards ids it has been given, so if this push
    is lost, a group that should be silenced simply stays silenced — the failure mode is more
    privacy, never less. The periodic session keep-alive is a natural place to retry later.
    """
    try:
        from apps.channels.providers.personal_unofficial.adapter import SidecarError, get_adapter
    except ImportError:  # Phase 2b not installed
        return

    group_ids = list(
        ZaloGroup.objects.filter(channel=channel, status=GroupStatus.ACTIVE).values_list(
            "zalo_group_id", flat=True
        )
    )
    try:
        get_adapter().set_group_allowlist(channel, group_ids)
    except SidecarError:
        pass


def _epoch_ms(moment) -> int:
    return int(moment.timestamp() * 1000) if moment else 0


def _claim_draft(draft: GroupReplyDraft, user) -> None:
    """Take the draft for sending, atomically: PENDING -> APPROVED. Two people pressing "Gửi"
    at once, a double click, or a click racing the auto-send task can then only win once, so
    the group never gets the same message twice."""
    claimed = GroupReplyDraft.objects.filter(
        pk=draft.pk, status=GroupReplyDraft.Status.PENDING
    ).update(status=GroupReplyDraft.Status.APPROVED, handled_by=user, handled_at=timezone.now())
    if not claimed:
        raise SendNotAllowed("Bản nháp này đã được xử lý.")


def _release_draft(draft: GroupReplyDraft) -> None:
    """The send did not happen: back to the queue so a person can try again."""
    GroupReplyDraft.objects.filter(pk=draft.pk, status=GroupReplyDraft.Status.APPROVED).update(
        status=GroupReplyDraft.Status.PENDING, handled_by=None, handled_at=None
    )
    draft.refresh_from_db()


def reject_draft(draft: GroupReplyDraft, *, user) -> GroupReplyDraft:
    rejected = GroupReplyDraft.objects.filter(
        pk=draft.pk, status=GroupReplyDraft.Status.PENDING
    ).update(status=GroupReplyDraft.Status.REJECTED, handled_by=user, handled_at=timezone.now())
    if not rejected:
        raise SendNotAllowed("Bản nháp này đã được xử lý.")
    draft.refresh_from_db()
    return draft


def send_draft(draft: GroupReplyDraft, *, text: str, user) -> GroupReplyDraft:
    """Send an approved (or edited) draft now. Re-checks the speech budget at send time,
    since time has passed since the draft was written and another draft may have used it up.
    """
    try:
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            SidecarError,
            get_adapter,
        )
    except ImportError:  # Phase 2b not installed
        raise SendNotAllowed("Kênh Zalo cá nhân chưa được cài đặt.") from None

    group = draft.group
    if draft.status != GroupReplyDraft.Status.PENDING:
        raise SendNotAllowed("Bản nháp này đã được xử lý.")
    if not group.is_active:
        raise SendNotAllowed("Nhóm không còn đang chạy.")
    decision = decide(group, draft.trigger_message)
    if not decision.should_reply and decision.reason in RATE_REASONS:
        raise SendNotAllowed("Đã đạt hạn mức số lần trả lời của nhóm, thử lại sau.")
    _claim_draft(draft, user)
    try:
        result = get_adapter().send_group_text(
            group.channel,
            group.zalo_group_id,
            text,
            mention_uid=draft.mention_uid,
            mention_name=draft.mention_name,
            quote_msg_id=draft.trigger_message.zalo_msg_id,
            quote_cli_msg_id=draft.trigger_message.zalo_cli_msg_id,
            quote_from_id=draft.trigger_message.from_zalo_uid,
            quote_text=draft.trigger_message.text,
            quote_ts_ms=_epoch_ms(draft.trigger_message.zalo_timestamp),
        )
    except RestrictionDetected as exc:
        _release_draft(draft)
        raise SendNotAllowed(f"Zalo có dấu hiệu hạn chế: {exc}") from exc
    except SidecarError as exc:
        _release_draft(draft)
        raise SendNotAllowed(f"Không gửi được: {exc}") from exc
    if not result.ok:
        _release_draft(draft)
        raise SendNotAllowed(result.error or "Gửi thất bại.")
    with transaction.atomic():
        draft.status = GroupReplyDraft.Status.SENT
        draft.handled_by = user
        draft.handled_at = timezone.now()
        draft.draft_text = text
        draft.hold_reason = ""
        draft.save(
            update_fields=["status", "handled_by", "handled_at", "draft_text", "hold_reason"]
        )
        GroupMessage.objects.create(
            tenant=group.tenant,
            group=group,
            direction=GroupMessage.Direction.OUTBOUND,
            zalo_msg_id=result.message_id,
            zalo_cli_msg_id=result.cli_message_id,
            text=text,
            zalo_timestamp=timezone.now(),
            idempotency_key=f"{APP_SENT_PREFIX}{draft.pk}",
            data_origin=group.data_origin,
        )
    return draft
