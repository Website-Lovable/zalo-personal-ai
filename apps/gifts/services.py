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

from apps.channels.models import ChannelMode
from apps.groups.models import GroupMessage, GroupStatus, ZaloGroup
from apps.groups.persona import group_assistant_name, group_intro, group_owner_name

from . import keywords
from .compose import (
    SLOT_ORDER,
    already_sent_text,
    build_post_text,
    closing_text,
    delivered_in_group_text,
    delivery_text,
    intro_text,
    invite_text,
    no_open_gift_text,
    text_for_group,
)
from .files import gift_bytes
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

#: Mã "thả tim" của Zalo (zca-js Reactions.HEART), xem ``apps.ai_engine.prompt.REACTIONS``.
HEART_ICON = "/-heart"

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
    """Nhóm mà trợ lý được phép tự đăng: đang chạy, chủ đã bật "Tự động gửi", kênh chưa tắt AI."""
    return list(
        ZaloGroup.objects.filter(tenant=tenant, status=GroupStatus.ACTIVE, auto_send=True)
        .exclude(channel__mode=ChannelMode.OFF)
        .select_related("channel", "tenant")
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

    adder = (group.added_by_name or "").strip()
    text = text_for_group(
        intro_text(
            added_by=f"@{adder}" if adder else "",
            owner_title=group_owner_name(group.tenant, group),
        ),
        group_intro(group.tenant, group),
        group_assistant_name(group.tenant, group),
    )
    # @ thật người đã đưa trợ lý vào nhóm (nếu biết), ngoài @All ở đầu tin.
    mentions = [{"uid": group.added_by_uid, "name": adder}] if adder and group.added_by_uid else []
    try:
        result = get_adapter().send_group_text(
            group.channel,
            group.zalo_group_id,
            text,
            mention_uid="-1",
            mention_name="All",
            mentions=mentions,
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


def _reply_in_group(request: GiftRequest, message: GroupMessage, text: str, tag: str) -> bool:
    """Reply ngay dưới tin của người xin quà, có @ đúng người đó (không @All)."""
    try:
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            SidecarError,
            get_adapter,
        )
    except ImportError:  # gói Zalo cá nhân có thể gỡ ra (CLAUDE.md quy tắc 2)
        request.note = "Kênh Zalo cá nhân chưa được cài đặt."
        request.save(update_fields=["note", "updated_at"])
        return False

    group = request.group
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
        request.note = f"Reply trong nhóm lỗi: {exc}"[:255]
        request.save(update_fields=["note", "updated_at"])
        return False
    if not result.ok:
        request.note = f"Reply trong nhóm lỗi: {result.error}"[:255]
        request.save(update_fields=["note", "updated_at"])
        return False
    GroupMessage.objects.create(
        tenant=group.tenant,
        group=group,
        direction=GroupMessage.Direction.OUTBOUND,
        zalo_msg_id=str(result.message_id)[:100],
        zalo_cli_msg_id=str(result.cli_message_id)[:100],
        text=text,
        idempotency_key=f"zalogroup-out:{tag}:{request.pk}"[:255],
        zalo_timestamp=timezone.now(),
        data_origin=group.data_origin,
    )
    return True


def confirm_in_group(request: GiftRequest, message: GroupMessage) -> bool:
    """Báo trong nhóm là quà đã sang Zalo riêng rồi, nhắc khách mở ra xem."""
    group = request.group
    text = delivered_in_group_text(request.member_name, group_intro(group.tenant, group))
    sent = _reply_in_group(request, message, text, "delivered")
    if sent:
        request.confirmed_at = timezone.now()
        request.save(update_fields=["confirmed_at", "updated_at"])
    return sent


def say_no_gift_open(group: ZaloGroup, message: GroupMessage) -> bool:
    """Có người gõ QUÀ khi nhóm chưa có món nào đang mở: trả lời gọn, không im lặng."""
    return _reply_plain(
        group, message, no_open_gift_text(group_intro(group.tenant, group)), "nogift"
    )


def say_already_sent(request: GiftRequest, message: GroupMessage) -> bool:
    """Khách xin lại đúng món đã nhận: nhắc xem Zalo riêng, chỉ nhắc MỘT lần cho mỗi lượt."""
    group = request.group
    key = f"zalogroup-out:again:{request.pk}"
    if GroupMessage.objects.filter(group=group, idempotency_key=key).exists():
        return False  # đã nhắc rồi, nhắc nữa thành phiền
    return _reply_plain(
        group, message, already_sent_text(group_intro(group.tenant, group)), f"again:{request.pk}"
    )


def _reply_plain(group: ZaloGroup, message: GroupMessage, text: str, tag: str) -> bool:
    """Reply một câu cố định dưới tin của người vừa nhắn (không gắn với lượt xin quà nào)."""
    try:
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            SidecarError,
            get_adapter,
        )
    except ImportError:  # gói Zalo cá nhân có thể gỡ ra (CLAUDE.md quy tắc 2)
        return False
    try:
        result = get_adapter().send_group_text(
            group.channel,
            group.zalo_group_id,
            text,
            mention_uid=message.from_zalo_uid,
            mention_name=message.from_name or "anh chị",
            quote_msg_id=message.zalo_msg_id,
            quote_cli_msg_id=message.zalo_cli_msg_id,
            quote_from_id=message.from_zalo_uid,
            quote_text=message.text,
            quote_ts_ms=int(message.zalo_timestamp.timestamp() * 1000)
            if message.zalo_timestamp
            else 0,
        )
    except (RestrictionDetected, SidecarError) as exc:
        logger.warning("Gift reply (%s) in group %s failed: %s", tag, group.pk, exc)
        return False
    if not result.ok:
        logger.warning("Gift reply (%s) in group %s failed: %s", tag, group.pk, result.error)
        return False
    GroupMessage.objects.create(
        tenant=group.tenant,
        group=group,
        direction=GroupMessage.Direction.OUTBOUND,
        zalo_msg_id=str(result.message_id)[:100],
        zalo_cli_msg_id=str(result.cli_message_id)[:100],
        text=text,
        idempotency_key=f"zalogroup-out:{tag}:{message.pk}"[:255]
        if not tag.startswith("again:")
        else f"zalogroup-out:{tag}",
        zalo_timestamp=timezone.now(),
        data_origin=group.data_origin,
    )
    return True


def request_of(group: ZaloGroup, message: GroupMessage, item) -> GiftRequest | None:
    """Lượt xin quà đã có của chính người này cho chính món này."""
    return (
        GiftRequest.objects.filter(
            tenant=group.tenant, group=group, item=item, zalo_uid=message.from_zalo_uid
        )
        .select_related("gift", "group", "group__channel", "tenant")
        .first()
    )


def invite_requester(request: GiftRequest, message: GroupMessage) -> None:
    """Chỉ dùng khi KHÔNG gửi riêng được: nói rõ Zalo khách chặn tin người lạ, mời kết bạn.

    Anh Sơn 16/12/2026: "việc kêu gọi kết bạn để nhận quà không mang tính bắt buộc" - nên
    đây là đường dự phòng, không còn là bước bắt buộc của mọi lượt xin quà.
    """
    group = request.group
    text = invite_text(request.member_name, group_intro(group.tenant, group))
    if _reply_in_group(request, message, text, "invite"):
        request.status = GiftRequest.Status.INVITED
        request.invited_at = timezone.now()
        request.save(update_fields=["status", "invited_at", "updated_at"])


def serve_wait_seconds(request: GiftRequest) -> int:
    """Bao nhiêu giây nữa mới trao quà: đúng nhịp người thật của bộ não V5.13.

    Đọc tin vài giây rồi "gõ" theo độ dài tin sắp gửi, cộng thêm thời gian lấy file quà -
    chứ không phải vừa thấy chữ QUÀ là bắn ra ngay (anh Sơn 16/12/2026).
    """
    from apps.ai_engine.pipeline import human_compose_seconds

    group = request.group
    text = delivered_in_group_text(request.member_name, group_intro(group.tenant, group))
    return int(round(human_compose_seconds(text, heavy=True)))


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
    """Gửi quà vào Zalo riêng: KÈM CHÍNH FILE .html, không chỉ gửi link.

    Anh Sơn 16/12/2026: khách ngại bấm link lạ, nên gửi thẳng file để bấm vào là xem được.
    Lấy không được file thì vẫn gửi link (thà bấm link còn hơn không nhận được quà).

    Gửi được: True. Không gửi được (Zalo khách chặn tin người lạ, sidecar lỗi): False, lý do
    nằm ở ``request.note`` - lượt gọi bên ngoài quyết định có mời kết bạn trong nhóm không.
    """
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
    adapter = get_adapter()
    intro = group_intro(group.tenant, group)
    attachment = gift_bytes(request.gift)
    # Gửi FILE TRƯỚC rồi mới gửi lời nhắn: nếu file hỏng thì chỉ còn đúng một tin (bản có
    # link), chứ không phải một tin hứa "file ở ngay dưới đây" rồi một tin link nữa
    # (anh Sơn 17/12/2026 nhận được đúng cảnh đó).
    sent_file = ""
    if attachment is not None:
        data, filename = attachment
        try:
            sent_file = adapter.send_file(group.channel, thread_id, data, filename)
        except RestrictionDetected as exc:
            request.status = GiftRequest.Status.FAILED
            request.note = f"Gửi quà riêng lỗi: {exc}"[:255]
            request.save(update_fields=["status", "note", "updated_at"])
            return False
        except SidecarError as exc:
            logger.warning("Gift file for request %s failed: %s", request.pk, exc)
    text = delivery_text(request.gift, intro, with_file=bool(sent_file))
    try:
        result = adapter.send_text(group.channel, thread_id, text)
    except (RestrictionDetected, SidecarError) as exc:
        if sent_file:
            # File đã sang tay khách rồi: coi như đã trao, chỉ thiếu lời nhắn kèm.
            request.status = GiftRequest.Status.DELIVERED
            request.delivered_at = timezone.now()
            request.note = f"Gửi được file nhưng không gửi được lời nhắn: {exc}"[:255]
            request.save(update_fields=["status", "delivered_at", "note", "updated_at"])
            return True
        request.status = GiftRequest.Status.FAILED
        request.note = f"Gửi quà riêng lỗi: {exc}"[:255]
        request.save(update_fields=["status", "note", "updated_at"])
        return False
    if not result.ok and not sent_file:
        request.status = GiftRequest.Status.FAILED
        request.note = f"Gửi quà riêng lỗi: {result.error}"[:255]
        request.save(update_fields=["status", "note", "updated_at"])
        return False
    if attachment is None:
        request.note = (
            "Chưa lấy được file quà, đã gửi link thay thế."
            if request.gift.file_url
            else "Món quà này chưa có file lẫn link."
        )[:255]
    elif not sent_file:
        request.note = "File không gửi được, đã gửi link thay thế."[:255]
    else:
        request.note = ""
    request.status = GiftRequest.Status.DELIVERED
    request.delivered_at = timezone.now()
    request.save(update_fields=["status", "delivered_at", "note", "updated_at"])
    return True


def close_after_thanks(request: GiftRequest, conversation, message) -> None:
    """Khách cảm ơn sau khi nhận quà: thả tim, chốt một câu, rồi khép lượt này lại.

    Anh Sơn 16/12/2026. Khách hỏi sang tư vấn / khóa học / phần mềm / giải pháp AI thì KHÔNG
    đi đường này - luồng tư vấn bình thường chạy tiếp và vẫn xin nhu cầu + số điện thoại để
    đẩy lead sang CRS.
    """
    try:
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            SidecarError,
            get_adapter,
        )
    except ImportError:  # gói Zalo cá nhân có thể gỡ ra (CLAUDE.md quy tắc 2)
        return
    adapter = get_adapter()
    channel = conversation.channel
    thread_id = conversation.contact.zalo_user_id
    try:
        adapter.react(
            channel,
            thread_id,
            message.zalo_message_id,
            message.zalo_cli_message_id,
            HEART_ICON,
        )
    except (RestrictionDetected, SidecarError) as exc:  # thả tim hỏng không chặn câu chốt
        logger.info("Heart on thanks failed (request %s): %s", request.pk, exc)
    group = request.group
    text = closing_text(group_intro(group.tenant, group))
    try:
        adapter.send_text(channel, thread_id, text)
    except (RestrictionDetected, SidecarError) as exc:
        logger.warning("Closing line failed (request %s): %s", request.pk, exc)
        return
    request.closed_at = timezone.now()
    request.save(update_fields=["closed_at", "updated_at"])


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
