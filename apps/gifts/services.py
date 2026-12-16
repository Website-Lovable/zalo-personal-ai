"""Luồng chương trình quà: đăng bài 9h, nhận "QUÀ", mời kết bạn, trao quà riêng, lệnh DỪNG.

Mọi thứ ở đây chỉ chạm vào nhóm đang "Đang chạy" + "Tự động gửi" và chỉ khi công tắc chung
``GiftProgram.posts_enabled`` còn bật (quyết định của chủ 16/12/2026).
"""

from __future__ import annotations

import logging
import secrets
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.groups.models import GroupMessage, GroupStatus, ZaloGroup
from apps.groups.persona import group_assistant_name, group_intro

from . import keywords
from .compose import (
    SLOT_ORDER,
    build_post_text,
    delivery_text,
    intro_text,
    invite_text,
    text_for_group,
)
from .models import GiftItem, GiftPost, GiftPostItem, GiftProgram, GiftRequest
from .rotation import (
    department_of,
    departments_for,
    gifts_already_scheduled,
    pick_gift,
    week_start,
)

logger = logging.getLogger(__name__)

#: Trong bao lâu sau bài quà thì một tin "QUÀ" vẫn được tính cho bài đó.
ASK_WINDOW = timedelta(days=4)

#: Khoá nhận ra tin quà của ứng dụng trong nhóm (kèm mã món quà và mã nhóm).
GIFT_SENT_PREFIX = "zalogroup-out:gift:"


class GiftFlowError(Exception):
    """Lý do (tiếng Việt) một bước của chương trình quà không chạy được."""


def gift_names(group) -> list[str]:
    """Tên trợ lý trong nhóm đó, để "@AI SoNai QUÀ" được hiểu là xin quà.

    Tên hiển thị trên Zalo (ví dụ "Tro Ly Sonai") thường KHÁC tên trợ lý đặt trong nhóm
    ("AI SoNai"), mà khách @ theo tên hiển thị - nên phải lấy cả hai.
    """
    channel = getattr(group, "channel", None)
    config = getattr(channel, "config", None) or {}
    return [
        (getattr(group, "assistant_name", "") or ""),
        group_assistant_name(group.tenant, group),
        str(config.get("zalo_display_name") or ""),
        (getattr(channel, "name", "") or ""),
    ]


def is_gift_request(text: str, group=None) -> bool:
    return keywords.is_gift_request(text, names=gift_names(group) if group else ())


def is_stop_command(text: str, group=None) -> bool:
    return keywords.is_stop_command(text, names=gift_names(group) if group else ())


def eligible_groups(tenant) -> list[ZaloGroup]:
    """Nhóm mà trợ lý được phép tự đăng: đang chạy và chủ đã bật "Tự động gửi"."""
    return list(
        ZaloGroup.objects.filter(
            tenant=tenant, status=GroupStatus.ACTIVE, auto_send=True
        ).select_related("channel", "tenant")
    )


def plan_week(tenant, week: date | None = None) -> list[GiftPost]:
    """Soạn (hoặc lấy lại) 3 lượt quà của một tuần: 9h thứ Ba, thứ Năm, thứ Bảy.

    Không gửi gì, chỉ ghi lịch ở trạng thái nháp chờ anh Sơn duyệt. Mỗi lượt MỘT món cho MỘT
    phòng ban (anh Sơn 16/12: "tốt nhất là chỉ nên gửi 1 tin nhắn 1 quà thôi"); muốn nhiều hơn
    thì chỉnh ``GiftProgram.gifts_per_slot``. Quà đã gửi một lần không bao giờ được chọn lại.
    """
    week = week or week_start(timezone.localdate())
    existing = list(GiftPost.objects.filter(tenant=tenant, week_start=week))
    if existing:
        return sorted(existing, key=lambda post: post.slot)
    program = GiftProgram.for_tenant(tenant)
    per_slot = max(1, program.gifts_per_slot)
    slot_departments = departments_for(week, per_slot)
    used: list[int] = gifts_already_scheduled(tenant)
    posts: list[GiftPost] = []
    sent_so_far = GiftPostItem.objects.filter(
        tenant=tenant, post__status=GiftPost.Status.SENT
    ).count()
    # Chọn quà TRƯỚC, rồi mới ghi phòng ban theo đúng món được chọn: lịch xoay vòng chỉ nói
    # thứ tự ưu tiên, còn nhãn "dành cho phòng ..." phải đúng với nội dung món quà.
    chosen: list[list[tuple[GiftItem, str]]] = []
    for position, _slot in enumerate(SLOT_ORDER):
        picked: list[tuple[GiftItem, str]] = []
        for wanted in slot_departments[position]:
            gift = pick_gift(tenant, wanted, exclude_ids=used)
            if gift is None:
                # "trường hợp quà sản xuất ra không có đủ thì ngày đó phòng ban theo lịch
                # xoay vòng sẽ không được nhận" - bỏ qua phòng này, không bịa quà.
                logger.info("No gift left for %s (tenant %s)", wanted, tenant.pk)
                continue
            used.append(gift.pk)
            picked.append((gift, department_of(gift, wanted)))
        chosen.append(picked)
    plan = []
    for position, slot in enumerate(SLOT_ORDER):
        following = chosen[position + 1] if position + 1 < len(SLOT_ORDER) else []
        next_slot = SLOT_ORDER[position + 1] if position + 1 < len(SLOT_ORDER) else ""
        plan.append((slot, chosen[position], following, next_slot))
    for slot, picks, next_picks, next_slot in plan:
        post = GiftPost.objects.create(
            tenant=tenant,
            week_start=week,
            slot=slot,
            approval_token=secrets.token_urlsafe(32)[:43],
            data_origin=getattr(tenant, "data_origin", "real"),
        )
        order = 0
        for gift, department in picks:
            order += 1
            sent_so_far += 1
            GiftPostItem.objects.create(
                tenant=tenant,
                post=post,
                gift=gift,
                department=department,
                order=order,
                post_text=build_post_text(
                    gift,
                    slot=slot,
                    department=department,
                    next_department=next_picks[0][1] if next_picks else "",
                    next_slot=next_slot,
                    number=sent_so_far,
                ),
                data_origin=gift.data_origin,
            )
        if order == 0:
            post.status = GiftPost.Status.SKIPPED
            post.skip_reason = "Kho quà không còn món nào chưa gửi."
            post.save(update_fields=["status", "skip_reason", "updated_at"])
        posts.append(post)
    if all(post.status == GiftPost.Status.SKIPPED for post in posts):
        raise GiftFlowError("Kho quà chưa có món nào đủ điều kiện đăng (ĐÃ DUYỆT + có link).")
    return posts


def approve_week(tenant, week: date, *, by_token: str = "") -> list[GiftPost]:
    """Duyệt cả 2 bài của tuần bằng một lần bấm (đúng cách chủ chốt 16/12/2026)."""
    posts = list(GiftPost.objects.filter(tenant=tenant, week_start=week))
    if not posts:
        raise GiftFlowError("Tuần này chưa có lịch quà.")
    now = timezone.now()
    for post in posts:
        if post.status == GiftPost.Status.DRAFT and post.items.exists():
            post.status = GiftPost.Status.APPROVED
            post.approved_at = now
            post.skip_reason = ""
            post.save(update_fields=["status", "approved_at", "skip_reason", "updated_at"])
    return posts


def introduce_group(group: ZaloGroup) -> str:
    """Tin tự giới thiệu lần đầu vào một nhóm, có nhắc cả nhóm (@All).

    Chỉ gửi đúng một lần cho mỗi nhóm (``ZaloGroup.introduced_at``): một nhóm bị chào hai lần
    đọc như spam. Trả về mã tin của Zalo, hoặc chuỗi rỗng nếu nhóm đã được chào rồi.
    """
    if group.introduced_at:
        return ""
    try:
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            SidecarError,
            get_adapter,
        )
    except ImportError:  # gói Zalo cá nhân có thể gỡ ra (CLAUDE.md quy tắc 2)
        raise GiftFlowError("Kênh Zalo cá nhân chưa được cài đặt.") from None

    text = text_for_group(
        intro_text(),
        group_intro(group.tenant, group),
        group_assistant_name(group.tenant, group),
    )
    try:
        result = get_adapter().send_group_text(
            group.channel,
            group.zalo_group_id,
            text,
            mention_uid="-1",
            mention_name="All",
        )
    except RestrictionDetected as exc:
        raise GiftFlowError(f"Zalo có dấu hiệu hạn chế: {exc}") from exc
    except SidecarError as exc:
        raise GiftFlowError(f"Không gửi được: {exc}") from exc
    if not result.ok:
        raise GiftFlowError(result.error or "Gửi thất bại.")
    GroupMessage.objects.create(
        tenant=group.tenant,
        group=group,
        direction=GroupMessage.Direction.OUTBOUND,
        zalo_msg_id=str(result.message_id)[:100],
        zalo_cli_msg_id=str(result.cli_message_id)[:100],
        text=text,
        idempotency_key=f"zalogroup-out:intro:{group.pk}"[:255],
        zalo_timestamp=timezone.now(),
        data_origin=group.data_origin,
    )
    group.introduced_at = timezone.now()
    group.save(update_fields=["introduced_at", "updated_at"])
    return str(result.message_id)


def post_item_to_group(item: GiftPostItem, group: ZaloGroup) -> str:
    """Đăng MỘT món quà vào một nhóm, có nhắc cả nhóm (@All). Trả về mã tin của Zalo."""
    try:
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            SidecarError,
            get_adapter,
        )
    except ImportError:  # gói Zalo cá nhân có thể gỡ ra (CLAUDE.md quy tắc 2)
        raise GiftFlowError("Kênh Zalo cá nhân chưa được cài đặt.") from None

    text = text_for_group(
        item.post_text,
        group_intro(group.tenant, group),
        group_assistant_name(group.tenant, group),
    )
    try:
        result = get_adapter().send_group_text(
            group.channel,
            group.zalo_group_id,
            text,
            # uid "-1" là mã Zalo dùng cho "@All"; sidecar tự chèn "@All" ở đầu tin.
            mention_uid="-1",
            mention_name="All",
        )
    except RestrictionDetected as exc:
        raise GiftFlowError(f"Zalo có dấu hiệu hạn chế: {exc}") from exc
    except SidecarError as exc:
        raise GiftFlowError(f"Không gửi được: {exc}") from exc
    if not result.ok:
        raise GiftFlowError(result.error or "Gửi thất bại.")
    GroupMessage.objects.create(
        tenant=group.tenant,
        group=group,
        direction=GroupMessage.Direction.OUTBOUND,
        zalo_msg_id=str(result.message_id)[:100],
        zalo_cli_msg_id=str(result.cli_message_id)[:100],
        text=text,
        # Mã tin này là chìa khoá: khách reply chữ QUÀ dưới tin nào thì nhận đúng món đó.
        idempotency_key=f"{GIFT_SENT_PREFIX}{item.pk}:{group.pk}"[:255],
        zalo_timestamp=timezone.now(),
        data_origin=group.data_origin,
    )
    GiftPostItem.objects.filter(pk=item.pk).update(posted_groups=item.posted_groups + 1)
    return str(result.message_id)


def item_for_message(group: ZaloGroup, message: GroupMessage, now=None) -> GiftPostItem | None:
    """Khách xin món nào: ưu tiên tin quà mà họ reply vào, nếu không thì món mới nhất."""
    now = now or timezone.now()
    if message.quote_msg_id:
        # Zalo trả tin trích dẫn theo mã của máy gửi (``cliMsgId``), còn lúc gửi mình nhận
        # được mã máy chủ (``msgId``) - phải tra cả hai, nếu không không bao giờ khớp.
        quoted = (
            GroupMessage.objects.filter(
                group=group,
                direction=GroupMessage.Direction.OUTBOUND,
                idempotency_key__startswith=GIFT_SENT_PREFIX,
            )
            .filter(Q(zalo_msg_id=message.quote_msg_id) | Q(zalo_cli_msg_id=message.quote_msg_id))
            .first()
        )
        if quoted is not None:
            item_id = quoted.idempotency_key[len(GIFT_SENT_PREFIX) :].split(":")[0]
            item = (
                GiftPostItem.objects.filter(pk=item_id, tenant=group.tenant)
                .select_related("gift", "post")
                .first()
            )
            if item is not None:
                return item
    return (
        GiftPostItem.objects.filter(
            tenant=group.tenant,
            post__status=GiftPost.Status.SENT,
            post__sent_at__gte=now - ASK_WINDOW,
        )
        .select_related("gift", "post")
        .order_by("-post__sent_at", "-order")
        .first()
    )


def record_request(group: ZaloGroup, message: GroupMessage) -> GiftRequest | None:
    """Ghi một lượt xin quà. Cùng người xin lại đúng món đó thì không ghi thêm."""
    item = item_for_message(group, message)
    if item is None:
        return None
    existing = GiftRequest.objects.filter(
        tenant=group.tenant, group=group, item=item, zalo_uid=message.from_zalo_uid
    ).first()
    if existing is not None:
        return None
    return GiftRequest.objects.create(
        tenant=group.tenant,
        group=group,
        post=item.post,
        item=item,
        gift=item.gift,
        zalo_uid=message.from_zalo_uid,
        member_name=message.from_name,
        data_origin=group.data_origin,
    )


def invite_requester(request: GiftRequest, message: GroupMessage) -> None:
    """Reply ngay dưới tin xin quà, mời kết bạn để nhận quà riêng (không @All)."""
    try:
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            SidecarError,
            get_adapter,
        )
    except ImportError:  # gói Zalo cá nhân có thể gỡ ra (CLAUDE.md quy tắc 2)
        request.note = "Kênh Zalo cá nhân chưa được cài đặt."
        request.save(update_fields=["note", "updated_at"])
        return

    group = request.group
    text = invite_text(request.member_name, group_intro(group.tenant, group))
    try:
        result = get_adapter().send_group_text(
            group.channel,
            group.zalo_group_id,
            text,
            mention_uid=request.zalo_uid,
            mention_name=request.member_name or "anh chị",
            quote_msg_id=message.zalo_msg_id,
            quote_cli_msg_id=message.zalo_cli_msg_id,
            quote_from_id=message.from_zalo_uid,
            quote_text=message.text,
            quote_ts_ms=int(message.zalo_timestamp.timestamp() * 1000)
            if message.zalo_timestamp
            else 0,
        )
    except (RestrictionDetected, SidecarError) as exc:
        request.note = f"Mời kết bạn lỗi: {exc}"[:255]
        request.save(update_fields=["note", "updated_at"])
        return
    if not result.ok:
        request.note = f"Mời kết bạn lỗi: {result.error}"[:255]
        request.save(update_fields=["note", "updated_at"])
        return
    GroupMessage.objects.create(
        tenant=group.tenant,
        group=group,
        direction=GroupMessage.Direction.OUTBOUND,
        zalo_msg_id=str(result.message_id)[:100],
        zalo_cli_msg_id=str(result.cli_message_id)[:100],
        text=text,
        idempotency_key=f"zalogroup-out:invite:{request.pk}"[:255],
        zalo_timestamp=timezone.now(),
        data_origin=group.data_origin,
    )
    request.status = GiftRequest.Status.INVITED
    request.invited_at = timezone.now()
    request.save(update_fields=["status", "invited_at", "updated_at"])


def pending_for_uid(tenant, channel, zalo_uid: str) -> GiftRequest | None:
    """Lượt xin quà đang chờ trao của một người, tìm theo chính uid Zalo của họ."""
    return (
        GiftRequest.objects.filter(
            tenant=tenant,
            zalo_uid=zalo_uid,
            status__in=[GiftRequest.Status.ASKED, GiftRequest.Status.INVITED],
            group__channel=channel,
        )
        .select_related("gift", "group", "tenant")
        .order_by("id")
        .first()
    )


def deliver_gift(request: GiftRequest, thread_id: str) -> bool:
    """Gửi link quà vào Zalo riêng, chỉ khi chính khách đã nhắn trước (gọi từ signal)."""
    try:
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            SidecarError,
            get_adapter,
        )
    except ImportError:  # gói Zalo cá nhân có thể gỡ ra (CLAUDE.md quy tắc 2)
        request.status = GiftRequest.Status.FAILED
        request.note = "Kênh Zalo cá nhân chưa được cài đặt."
        request.save(update_fields=["status", "note", "updated_at"])
        return False

    group = request.group
    text = delivery_text(request.gift, group_intro(group.tenant, group))
    try:
        result = get_adapter().send_text(group.channel, thread_id, text)
    except (RestrictionDetected, SidecarError) as exc:
        request.status = GiftRequest.Status.FAILED
        request.note = f"Gửi quà riêng lỗi: {exc}"[:255]
        request.save(update_fields=["status", "note", "updated_at"])
        return False
    if not result.ok:
        request.status = GiftRequest.Status.FAILED
        request.note = f"Gửi quà riêng lỗi: {result.error}"[:255]
        request.save(update_fields=["status", "note", "updated_at"])
        return False
    request.status = GiftRequest.Status.DELIVERED
    request.delivered_at = timezone.now()
    request.note = ""
    request.save(update_fields=["status", "delivered_at", "note", "updated_at"])
    return True


def stop_group(group: ZaloGroup, reason: str) -> None:
    """Một thành viên nhắn DỪNG: tạm dừng đúng nhóm đó và báo chủ."""
    with transaction.atomic():
        group.status = GroupStatus.PAUSED
        group.auto_send = False
        group.save(update_fields=["status", "auto_send", "updated_at"])
    from apps.groups.services import sync_allowlist

    sync_allowlist(group.channel)
    notify_owner(
        group.tenant,
        f"Nhóm “{group}” vừa có người nhắn DỪNG. Em đã tạm dừng nhóm đó và không đăng quà nữa. "
        f"Nội dung: {reason[:200]}",
    )


def notify_owner(tenant, text: str) -> str:
    """Nhắn cho chủ trên Zalo (dùng chính kênh báo lead/cảnh báo đã cấu hình)."""
    from types import SimpleNamespace

    from apps.integrations.crs.services import notify_owner_zalo
    from apps.ops.alerts import zalo_target

    channel, user_id = zalo_target(tenant)
    if channel is None:
        logger.warning("Gift programme: no Zalo target for tenant %s", tenant.pk)
        return "zalo:not_configured"
    return notify_owner_zalo(
        SimpleNamespace(tenant_id=tenant.pk, notify_channel=channel, notify_zalo_user_id=user_id),
        text,
    )


def program_enabled(tenant) -> bool:
    return GiftProgram.for_tenant(tenant).posts_enabled
