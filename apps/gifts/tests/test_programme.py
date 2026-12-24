"""Chương trình "Quà AI 9h Thứ Hai - Thứ Năm": lịch, duyệt, đăng, XIN, trao quà riêng, DỪNG."""

from datetime import date, timedelta

import pytest
from django.utils import timezone

from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
from apps.gifts import services
from apps.gifts.compose import build_post_text
from apps.gifts.models import GiftItem, GiftPost, GiftPostItem, GiftProgram, GiftRequest
from apps.gifts.report import weekly_report_text
from apps.gifts.rotation import (
    ROTA,
    departments_for,
    gifts_already_scheduled,
    pick_gift,
    week_start,
)
from apps.groups.models import GroupMessage, GroupStatus, ZaloGroup
from tests.factories import ChannelFactory, TenantFactory

pytestmark = pytest.mark.django_db


def _gift(tenant, code="#S-001", **kwargs):
    defaults = {
        "title": "Bộ câu trả lời khách chê đắt",
        "department": "Sales",
        "topic": "Trả lời khách chê đắt",
        "gift_type": "DÙNG THỬ",
        "file_url": "https://docs.google.com/document/d/abc/view",
        "approved": True,
    }
    defaults.update(kwargs)
    return GiftItem.objects.create(tenant=tenant, code=code, **defaults)


def _group(**kwargs):
    tenant = kwargs.pop("tenant", None)
    channel = kwargs.pop("channel", None) or ChannelFactory(
        channel_type="zalo_personal", **({"tenant": tenant} if tenant else {})
    )
    defaults = {
        "tenant": channel.tenant,
        "channel": channel,
        "zalo_group_id": "g-b2b",
        "name": "CSKH ZALO B2B",
        "status": GroupStatus.ACTIVE,
        "auto_send": True,
        "assistant_name": "AI SoNai",
        "owner_title": "GĐKD Học Viện AI",
        "owner_display": "Anh Sơn",
    }
    defaults.update(kwargs)
    return ZaloGroup.objects.create(**defaults)


def _inbound(group, text, uid="u9", name="Chị Hoa", msg_id="m1"):
    return GroupMessage.objects.create(
        tenant=group.tenant,
        group=group,
        direction=GroupMessage.Direction.INBOUND,
        zalo_msg_id=msg_id,
        from_zalo_uid=uid,
        from_name=name,
        text=text,
        idempotency_key=f"test:{group.pk}:{msg_id}",
        zalo_timestamp=timezone.now(),
    )


# --- xoay vòng và soạn bài ------------------------------------------------------------


def test_each_week_has_three_slots_of_different_departments():
    """Anh Sơn 16/12: 3 lượt một tuần (thứ Ba, thứ Năm, thứ Bảy), mỗi lượt một phòng ban."""
    slots = departments_for(date(2026, 12, 21))
    assert len(slots) == 3
    assert all(len(slot) == 1 for slot in slots)
    assert len({slot[0] for slot in slots}) == 3  # trong một tuần không phòng nào lặp
    # Tuần sau vòng xoay dịch đi, tuần thứ 5 quay lại đầu vòng.
    assert departments_for(date(2026, 12, 28)) != slots
    assert departments_for(date(2026, 12, 21) + timedelta(days=28)) == slots
    assert {dep for pair in ROTA for dep in pair} >= {slot[0] for slot in slots}


def test_more_than_one_gift_a_slot_never_names_the_same_department_twice():
    """Vẫn chỉnh lên 2 món/lượt được, khi đó các phòng ban trong tuần không được trùng nhau."""
    slots = departments_for(date(2026, 12, 21), 2)
    assert [len(slot) for slot in slots] == [2, 2, 2]
    assert len({dep for slot in slots for dep in slot}) == 6


def test_week_start_is_always_monday():
    assert week_start(date(2026, 12, 17)) == date(2026, 12, 14)
    assert week_start(date(2026, 12, 14)) == date(2026, 12, 14)


def test_pick_gift_skips_gifts_that_are_not_ready():
    tenant = TenantFactory()
    _gift(tenant, "#B-010", approved=False)
    _gift(tenant, "#B-011", file_url="")
    _gift(tenant, "#B-012", is_active=False)
    assert pick_gift(tenant, "Kinh doanh") is None
    ok = _gift(tenant, "#S-002", department="Sales")
    assert pick_gift(tenant, "Kinh doanh") == ok


def test_pick_gift_prefers_the_department_then_the_least_used():
    tenant = TenantFactory()
    _gift(tenant, "#M-001", department="Marketing", topic="Viết nội dung fanpage")
    sales = _gift(tenant, "#S-003", department="Sales", topic="Chốt đơn")
    assert pick_gift(tenant, "Kinh doanh") == sales
    assert pick_gift(tenant, "Marketing").code == "#M-001"


def test_post_text_only_uses_the_gift_row_and_never_writes_at_all_itself():
    tenant = TenantFactory()
    gift = _gift(tenant)
    text = build_post_text(
        gift,
        slot=GiftPost.Slot.TUE,
        department="Kinh doanh",
        next_department="Kế toán",
        next_slot=GiftPost.Slot.THU,
        number=3,
    )
    assert "Quà AI 9h Thứ Ba · Quà số 03 · Dành cho phòng Kinh doanh" in text
    assert gift.title in text
    assert "soạn chữ QUÀ" in text
    assert "Thứ Năm tới: quà cho phòng Kế toán." in text
    # sidecar tự chèn "@All", viết tay sẽ thành hai lần
    assert "@All" not in text
    # không có con số, giá hay cam kết nào do AI tự nghĩ
    assert "triệu" not in text and "%" not in text


def test_a_gift_sent_only_to_a_test_group_can_be_used_again(monkeypatch):
    from apps.gifts import tasks

    """Anh Sơn 17/12: nhóm TEST thì được dùng lại quà; chỉ nhóm khách thật mới khóa món đó."""
    FakePersonalAdapter.reset()
    group = _group()
    group.is_test = True
    group.save(update_fields=["is_test"])
    post = _approved_post(group)
    item = _first_item(post)
    # Lượt quà chỉ đăng đúng ngày của ô đó, lúc 9h; không chốt đồng hồ thì test đỏ giả.
    _pin_slot_day(monkeypatch, post)
    tasks.post_gift_slot(post.slot)
    item.gift.refresh_from_db()
    assert item.gift.posted_count == 0  # không khóa vì chỉ vào nhóm thử
    post.refresh_from_db()
    assert post.status == GiftPost.Status.SENT
    # Món đó vẫn được xếp cho tuần sau.
    assert item.gift_id not in gifts_already_scheduled(group.tenant)


# --- lịch tuần và duyệt ---------------------------------------------------------------


def test_plan_week_makes_three_slots_of_one_gift_and_waits_for_approval():
    """Anh Sơn 16/12: 3 lượt một tuần (thứ Ba, thứ Năm, thứ Bảy), mỗi lượt MỘT món."""
    tenant = TenantFactory()
    for code, department, topic in (
        ("#S-101", "Sales", "Chốt đơn trên Zalo"),
        ("#B-101", "Kế toán", "Hóa đơn và thuế"),
        ("#M-101", "Marketing", "Nội dung fanpage"),
        ("#V-101", "Vận hành", "Quy trình workflow"),
        ("#L-101", "Nhân sự", "Nội quy nhân viên"),
        ("#G-101", "Ban giám đốc", "Kế hoạch tổng kết"),
    ):
        _gift(tenant, code, department=department, topic=topic)
    posts = services.plan_week(tenant, date(2026, 12, 21))
    assert [p.slot for p in posts] == [
        GiftPost.Slot.TUE,
        GiftPost.Slot.THU,
        GiftPost.Slot.SAT,
    ]
    items = GiftPostItem.objects.all()
    assert items.count() == 3  # mỗi lượt đúng một món
    assert len({item.gift_id for item in items}) == 3  # không món nào lặp
    assert len({item.department for item in items}) == 3  # 3 phòng ban khác nhau
    assert {p.status for p in posts} == {GiftPost.Status.DRAFT}
    assert all(len(p.approval_token) > 20 for p in posts)
    # Gọi lại không tạo thêm lịch
    assert len(services.plan_week(tenant, date(2026, 12, 21))) == 3
    assert GiftPost.objects.count() == 3 and GiftPostItem.objects.count() == 3


def test_the_post_names_the_department_the_gift_is_really_for():
    """Anh Sơn: "nội dung text phải đúng với quà tặng và đúng với phòng ban mình cần gửi".

    Kho chỉ còn những món lệch với lịch xoay vòng thì phải ghi đúng phòng của MÓN QUÀ, không
    dán nhãn phòng đến lượt lên một món của phòng khác.
    """
    tenant = TenantFactory()
    _gift(tenant, "#B-014", department="Kế toán", topic="5 việc kế toán giao cho AI")
    _gift(tenant, "#C-007", department="Vận hành", topic="AI điều khiển máy tính, quy trình")
    _gift(tenant, "#B-015", department="Ban giám đốc", topic="Bảng ROI ngân sách, giám đốc")
    services.plan_week(tenant, date(2026, 12, 28))
    pairs = {
        item.gift.code: item.department
        for item in GiftPostItem.objects.select_related("gift").all()
    }
    assert pairs == {
        "#B-014": "Kế toán",
        "#C-007": "Vận hành",
        "#B-015": "Ban giám đốc",
    }


def test_a_gift_already_scheduled_is_never_picked_again():
    """ "1 món quà không được gửi đi gửi lại 2 lần" (anh Sơn 16/12)."""
    tenant = TenantFactory()
    for i in range(8):
        _gift(tenant, f"#S-20{i}", department="Sales")
    services.plan_week(tenant, date(2026, 12, 21))
    first = set(GiftPostItem.objects.values_list("gift_id", flat=True))

    services.plan_week(tenant, date(2026, 12, 28))
    second = set(GiftPostItem.objects.values_list("gift_id", flat=True)) - first

    assert first and second and not (first & second)


def test_a_department_is_skipped_when_the_store_runs_dry():
    tenant = TenantFactory()
    _gift(tenant, "#S-301", department="Sales")
    posts = services.plan_week(tenant, date(2026, 12, 21))
    assert GiftPostItem.objects.count() == 1  # chỉ đủ một món
    empty = [p for p in posts if not p.items.exists()]
    assert empty and empty[0].status == GiftPost.Status.SKIPPED


def test_plan_week_says_why_when_the_store_has_nothing_ready():
    tenant = TenantFactory()
    _gift(tenant, "#B-010", approved=False)
    with pytest.raises(services.GiftFlowError, match="Kho quà"):
        services.plan_week(tenant, date(2026, 12, 21))


def test_approve_week_approves_both_posts_at_once():
    tenant = TenantFactory()
    for i in range(4):
        _gift(tenant, f"#S-40{i}", department="Sales")
    services.plan_week(tenant, date(2026, 12, 21))
    services.approve_week(tenant, date(2026, 12, 21))
    assert list(GiftPost.objects.values_list("status", flat=True)) == [
        "approved",
        "approved",
        "approved",
    ]


def test_the_approval_link_approves_both_posts_without_logging_in(client):
    tenant = TenantFactory()
    for i in range(4):
        _gift(tenant, f"#S-50{i}", department="Sales")
    posts = services.plan_week(tenant, date(2026, 12, 21))

    page = client.get(f"/qua-tuan/{posts[0].approval_token}/")
    assert page.status_code == 200
    assert "Duyệt cả ba bài" in page.content.decode()

    done = client.post(f"/qua-tuan/{posts[0].approval_token}/")
    assert done.status_code == 200
    assert list(GiftPost.objects.values_list("status", flat=True)) == [
        "approved",
        "approved",
        "approved",
    ]
    assert client.get("/qua-tuan/khong-co-token-nay/").status_code == 404


# --- đăng bài 9h ----------------------------------------------------------------------


def _approved_post(group, slot=GiftPost.Slot.TUE, week=None, gifts=4):
    tenant = group.tenant
    for i in range(gifts):
        _gift(tenant, f"#S-7{i:02d}", department="Sales")
    week = week or week_start(timezone.localdate())
    services.plan_week(tenant, week)
    services.approve_week(tenant, week)
    return GiftPost.objects.get(tenant=tenant, week_start=week, slot=slot)


def _first_item(post):
    return post.items.select_related("gift").first()


def _pin_slot_day(monkeypatch, post, hour=9, minute=0):
    """Giả lập đồng hồ máy đúng ngày + giờ của ô đó (V5.20-1 chỉ cho đăng đúng ngày)."""
    from apps.gifts import tasks

    day = tasks.slot_date(post)
    when = timezone.localtime().replace(
        year=day.year, month=day.month, day=day.day, hour=hour, minute=minute
    )
    monkeypatch.setattr(tasks.timezone, "localtime", lambda *a, **k: when)
    return when


def test_post_to_group_mentions_everyone_and_signs_with_the_group_name():
    FakePersonalAdapter.reset()
    group = _group()
    post = _approved_post(group)

    services.post_item_to_group(_first_item(post), group)

    channel_id, group_id, text, *_ = FakePersonalAdapter.group_sent[0]
    assert group_id == "g-b2b"
    assert text.startswith("@All")
    assert text.rstrip().endswith("— AI SoNai - Trợ lý Anh Sơn GĐKD Học Viện AI")
    sent = GroupMessage.objects.get(direction=GroupMessage.Direction.OUTBOUND)
    assert sent.idempotency_key.startswith("zalogroup-out:gift:")


def test_the_slot_task_only_posts_to_groups_that_are_on_and_auto():
    FakePersonalAdapter.reset()
    group = _group()
    channel = group.channel
    _group(channel=channel, zalo_group_id="g-off", status=GroupStatus.ACTIVE, auto_send=False)
    _group(channel=channel, zalo_group_id="g-paused", status=GroupStatus.PAUSED)
    post = _approved_post(group)

    from apps.gifts import tasks

    tasks.post_gift_to_group(_first_item(post).pk, group.pk)
    assert [row[1] for row in FakePersonalAdapter.group_sent] == ["g-b2b"]
    assert services.eligible_groups(group.tenant) == [group]


def test_a_post_is_skipped_and_the_owner_told_when_the_machine_missed_nine(monkeypatch):
    FakePersonalAdapter.reset()
    group = _group()
    post = _approved_post(group)
    notices = []
    monkeypatch.setattr(services, "notify_owner", lambda tenant, text: notices.append(text))

    from apps.gifts import tasks

    monkeypatch.setattr(tasks.services, "notify_owner", lambda tenant, text: notices.append(text))
    _pin_slot_day(monkeypatch, post, hour=11, minute=30)
    tasks.post_gift_slot(post.slot)

    post.refresh_from_db()
    assert post.status == GiftPost.Status.SKIPPED
    assert "9h" in post.skip_reason
    assert FakePersonalAdapter.group_sent == []
    assert notices and "KHÔNG đăng" in notices[0]


def test_nothing_is_posted_while_the_programme_switch_is_off():
    FakePersonalAdapter.reset()
    group = _group()
    post = _approved_post(group)
    program = GiftProgram.for_tenant(group.tenant)
    program.posts_enabled = False
    program.save()

    from apps.gifts import tasks

    tasks.post_gift_to_group(_first_item(post).pk, group.pk)
    assert FakePersonalAdapter.group_sent == []


def test_a_new_group_is_introduced_once_with_the_schedule_and_how_to_get_a_gift():
    """Anh Sơn 16/12: vào nhóm mới phải tự giới thiệu - là ai, giúp gì, lịch và cách nhận quà."""
    FakePersonalAdapter.reset()
    group = _group()
    msg_id = services.introduce_group(group)
    assert msg_id
    sent = FakePersonalAdapter.group_sent[-1][2]
    assert "AI SoNai - Trợ lý Anh Sơn GĐKD Học Viện AI" in sent
    assert "thứ Ba, thứ Năm và thứ Bảy" in sent
    assert "soạn chữ QUÀ" in sent and "@AI SoNai QUÀ" in sent
    assert "DỪNG" in sent
    group.refresh_from_db()
    assert group.introduced_at is not None
    # Chào lần hai là spam: không gửi thêm tin nào nữa.
    before = len(FakePersonalAdapter.group_sent)
    assert services.introduce_group(group) == ""
    assert len(FakePersonalAdapter.group_sent) == before


# --- XIN, mời kết bạn, trao quà riêng ---------------------------------------------------


def test_the_gift_word_is_recognised_however_it_is_typed():
    """Anh Sơn 16/12: từ khóa là QUÀ, sai chính tả hay không dấu vẫn phải hiểu."""
    group = _group()
    for text in (
        "QUÀ",
        "quà",
        "QUA",
        "Quạ",
        "Quả",
        "nhận quà",
        "quà tặng",
        "xin quà",
        "XIN QUÀ",
        "Quà AI",
        "cho em xin quà với ạ",
        "@AI SoNai QUÀ",
        "mình muốn nhận quà",
        "quà đi em",
    ):
        assert services.is_gift_request(text, group), text
    for text in (
        "hay quá",
        "đắt quá anh ơi",
        "nhiều quá ạ",
        "hôm qua em bận",
        "gửi qua Zalo giúp em",
        "kết quả thế nào ạ",
        "em xem qua rồi",
        "bỏ qua nhé",
        "xin chào cả nhà",
        "em xin phép hỏi một chút",
        "cảm ơn anh",
    ):
        assert not services.is_gift_request(text, group), text


def test_the_gift_word_is_recognised_after_a_zalo_mention():
    """Lỗi thật 16/12: anh Sơn @ trợ lý theo TÊN HIỂN THỊ trên Zalo ("Tro Ly Sonai"), khác
    tên trợ lý đặt trong nhóm ("AI SoNai"), nên tin "@Tro Ly Sonai QUÀ" bị bỏ qua và AI trả
    lời thường. Mention phải được bóc ra trước khi xét từ khóa."""
    group = _group()
    for text in (
        "@Tro Ly Sonai QUÀ",
        "@Tro Ly Sonai quà",
        "@Tro Ly Sonai cho em xin quà với",
        "@Nguyễn Thế Sơn @Tro Ly Sonai QUÀ",
    ):
        assert services.is_gift_request(text, group), text
    for text in (
        "@Tro Ly Sonai bài này hay quá",
        "@Tro Ly Sonai cho anh hỏi chút",
    ):
        assert not services.is_gift_request(text, group), text


def test_stop_command_only_fires_on_the_shouted_word():
    """Anh Sơn chốt 17/12 (thẻ quyết định): giữ nguyên, chỉ chữ DỪNG viết hoa mới dừng."""
    group = _group()
    assert services.is_stop_command("DỪNG", group)
    assert services.is_stop_command("mọi người ơi DỪNG lại nhé", group)
    for text in ("dừng", "Dừng lại", "dừng xe lại", "sử dụng thế nào ạ", "đúng rồi em"):
        assert not services.is_stop_command(text, group), text


def test_the_invite_reply_is_only_for_a_zalo_that_blocks_strangers():
    """V5.18-3: kết bạn không còn là điều kiện - chỉ nói khi gửi riêng không sang được."""
    FakePersonalAdapter.reset()
    group = _group()
    post = _approved_post(group)
    services.post_item_to_group(_first_item(post), group)
    post.status = GiftPost.Status.SENT
    post.sent_at = timezone.now()
    post.save()
    message = _inbound(group, "QUÀ", msg_id="m-xin")

    request = services.record_request(group, message)
    services.invite_requester(request, message)

    request.refresh_from_db()
    assert request.status == GiftRequest.Status.INVITED
    invite = FakePersonalAdapter.group_sent[-1][2]
    assert "kết bạn" in invite
    assert "chặn tin nhắn từ người lạ" in invite  # nói rõ vì sao mới phải kết bạn
    assert _first_item(post).gift.file_url not in invite  # quà không bao giờ lộ trong nhóm
    # xin lần hai cùng một bài thì không ghi thêm lượt
    assert services.record_request(group, _inbound(group, "QUÀ", msg_id="m-xin2")) is None


def test_the_gift_only_goes_out_after_the_member_writes_privately():
    FakePersonalAdapter.reset()
    group = _group()
    post = _approved_post(group)
    post.status = GiftPost.Status.SENT
    post.sent_at = timezone.now()
    post.save()
    request = services.record_request(group, _inbound(group, "QUÀ", msg_id="m-xin3"))
    assert FakePersonalAdapter.sent == []  # chưa nhắn riêng thì chưa có gì gửi đi

    found = services.pending_for_uid(group.tenant, group.channel, "u9")
    assert found == request
    assert services.deliver_gift(request, "u9") is True

    request.refresh_from_db()
    assert request.status == GiftRequest.Status.DELIVERED
    assert request.gift.file_url in FakePersonalAdapter.sent[0][2]
    assert services.pending_for_uid(group.tenant, group.channel, "u9") is None


def test_delivery_failure_is_recorded_with_its_reason():
    FakePersonalAdapter.reset()
    group = _group()
    post = _approved_post(group)
    post.status = GiftPost.Status.SENT
    post.sent_at = timezone.now()
    post.save()
    request = services.record_request(group, _inbound(group, "QUÀ", msg_id="m-xin4"))
    FakePersonalAdapter.fail_next("error")

    assert services.deliver_gift(request, "u9") is False
    request.refresh_from_db()
    assert request.status == GiftRequest.Status.FAILED
    assert request.note


def test_stop_pauses_only_that_group_and_tells_the_owner(monkeypatch):
    FakePersonalAdapter.reset()
    group = _group()
    other = _group(channel=group.channel, zalo_group_id="g-2")
    notices = []
    monkeypatch.setattr(services, "notify_owner", lambda tenant, text: notices.append(text))

    services.stop_group(group, "DỪNG gửi quà nhé")

    group.refresh_from_db()
    other.refresh_from_db()
    assert group.status == GroupStatus.PAUSED and group.auto_send is False
    assert other.status == GroupStatus.ACTIVE and other.auto_send is True
    assert notices and "DỪNG" in notices[0]


# --- báo cáo tuần ----------------------------------------------------------------------


def test_weekly_report_counts_what_happened():
    FakePersonalAdapter.reset()
    group = _group()
    post = _approved_post(group)
    post.status = GiftPost.Status.SENT
    post.sent_at = timezone.now()
    post.save()
    services.record_request(group, _inbound(group, "QUÀ", msg_id="m-r1"))

    text = weekly_report_text(group.tenant)
    assert "Báo cáo tuần" in text
    assert "Lượt đăng: 1" in text
    assert "Người xin quà: 1" in text


# --- trang Nhóm Zalo và luồng tin nhóm thật ---------------------------------------------


def test_owner_sees_the_week_and_can_stop_the_whole_programme(client_a, tenant_a):
    for i in range(4):
        _gift(tenant_a, f"#S-80{i}", department="Sales")
    week = week_start(timezone.localdate() + timedelta(days=7))

    planned = client_a.post("/api/gifts/programme/", {"action": "plan"}, format="json")
    assert planned.status_code == 200 and len(planned.json()) == 3

    data = client_a.get("/api/gifts/programme/").json()
    assert [p["week_start"] for p in data["next_week"]] == [str(week)] * 3
    assert data["program"]["posts_enabled"] is True
    assert "Báo cáo tuần" in data["report"]

    approved = client_a.post("/api/gifts/programme/", {"action": "approve"}, format="json")
    assert {p["status"] for p in approved.json()} == {"approved"}

    off = client_a.patch("/api/gifts/programme/", {"posts_enabled": False}, format="json")
    assert off.status_code == 200
    assert GiftProgram.for_tenant(tenant_a).posts_enabled is False


def test_staff_cannot_stop_the_programme(tenant_a, admin_a):
    from conftest import auth_client

    res = auth_client(admin_a).patch(
        "/api/gifts/programme/", {"posts_enabled": False}, format="json"
    )
    assert res.status_code == 403
    assert GiftProgram.for_tenant(tenant_a).posts_enabled is True


def _group_event(group_id, text, msg_id, uid="u9", name="Chị Hoa"):
    from apps.channels.providers.base import ChannelEvent, InboundMessage

    message = InboundMessage(
        sender_id=uid,
        text=text,
        message_id=msg_id,
        sent_at=timezone.now(),
        sender_name=name,
        raw={"group_id": group_id},
    )
    return ChannelEvent(
        kind="group_message",
        event_name="group_message",
        dedupe_key=f"group:{group_id}:{msg_id}",
        user_id=group_id,
        message=message,
    )


def test_the_gift_word_in_a_real_group_message_never_reaches_the_ai_drafting(
    monkeypatch, django_capture_on_commit_callbacks
):
    """ "XIN" được chương trình quà xử lý; AI không soạn thêm một câu trả lời chồng lên."""
    from apps.groups import inbound as group_inbound
    from apps.groups import tasks as group_tasks

    FakePersonalAdapter.reset()
    group = _group()
    post = _approved_post(group)
    post.status = GiftPost.Status.SENT
    post.sent_at = timezone.now()
    post.save()
    drafted = []
    monkeypatch.setattr(group_tasks.generate_group_reply_draft, "delay", drafted.append)

    with django_capture_on_commit_callbacks(execute=True):
        handled = group_inbound.handle_group_message(
            group.channel, _group_event("g-b2b", "@AI SoNai QUÀ", "x1")
        )

    assert handled is True
    assert drafted == []  # không nhờ LLM trả lời câu "QUÀ"
    request = GiftRequest.objects.get()
    # V5.18-1: quà sang thẳng Zalo riêng, rồi báo lại trong nhóm - không bắt kết bạn.
    assert request.status == GiftRequest.Status.DELIVERED
    assert "Zalo riêng" in FakePersonalAdapter.group_sent[-1][2]
    assert FakePersonalAdapter.sent  # tin riêng kèm quà đã gửi


def test_a_shouted_stop_in_a_real_group_message_pauses_the_group(
    monkeypatch, django_capture_on_commit_callbacks
):
    from apps.groups import inbound as group_inbound

    FakePersonalAdapter.reset()
    group = _group()
    monkeypatch.setattr(services, "notify_owner", lambda tenant, text: None)

    with django_capture_on_commit_callbacks(execute=True):
        group_inbound.handle_group_message(group.channel, _group_event("g-b2b", "DỪNG", "s1"))

    group.refresh_from_db()
    assert group.status == GroupStatus.PAUSED


def test_the_private_message_of_the_requester_triggers_the_hand_over(
    monkeypatch, django_capture_on_commit_callbacks
):
    """Khách tự nhắn riêng -> signal gửi quà; người khác nhắn riêng thì không có gì xảy ra."""
    from apps.conversations.inbound import inbound_message_received
    from apps.conversations.models import Message
    from apps.gifts import tasks
    from tests.factories import ContactFactory, ConversationFactory, MessageFactory

    FakePersonalAdapter.reset()
    group = _group()
    post = _approved_post(group)
    post.status = GiftPost.Status.SENT
    post.sent_at = timezone.now()
    post.save()
    request = services.record_request(group, _inbound(group, "QUÀ", msg_id="m-dm"))
    queued = []
    monkeypatch.setattr(
        tasks.deliver_pending_gift, "delay", lambda *args: queued.append(args), raising=False
    )

    stranger = ConversationFactory(
        contact__channel=group.channel, contact__zalo_user_id="u-khac", tenant=group.tenant
    )
    with django_capture_on_commit_callbacks(execute=True):
        inbound_message_received.send(
            sender=Message,
            message=MessageFactory(conversation=stranger),
            conversation=stranger,
            channel=group.channel,
        )
    assert queued == []

    contact = ContactFactory(channel=group.channel, zalo_user_id="u9", tenant=group.tenant)
    conversation = ConversationFactory(contact=contact, tenant=group.tenant)
    with django_capture_on_commit_callbacks(execute=True):
        inbound_message_received.send(
            sender=Message,
            message=MessageFactory(conversation=conversation),
            conversation=conversation,
            channel=group.channel,
        )

    assert queued == [(request.pk, "u9")]


def test_a_failed_approval_notice_is_not_recorded_as_sent(monkeypatch):
    """Kênh báo tin ngắt kết nối (PC-02 16/12) thì không được ghi là đã gửi link duyệt."""
    from apps.gifts import tasks

    group = _group()
    for i in range(4):
        _gift(group.tenant, f"#S-90{i}", department="Sales")
    monkeypatch.setattr(
        tasks.services, "notify_owner", lambda tenant, text: "zalo:failed:channel_not_active"
    )

    tasks.prepare_weekly_approval()

    assert GiftPost.objects.filter(tenant=group.tenant).count() == 3
    assert GiftProgram.for_tenant(group.tenant).last_approval_sent_at is None

    monkeypatch.setattr(tasks.services, "notify_owner", lambda tenant, text: "zalo:ok")
    tasks.prepare_weekly_approval()
    assert GiftProgram.for_tenant(group.tenant).last_approval_sent_at is not None


def test_a_friend_request_is_accepted_without_any_message(monkeypatch):
    """Anh Sơn 16/12: khách kết bạn thì đồng ý - nhưng vẫn không nhắn trước ai bao giờ."""
    from apps.gifts import tasks

    FakePersonalAdapter.reset()
    group = _group()

    tasks.handle_friend_request(group.channel.pk, "u-moi")

    assert FakePersonalAdapter.friends_accepted == [(group.channel.pk, "u-moi")]
    assert FakePersonalAdapter.sent == []  # không nhắn gì cho tới khi họ nhắn trước

    program = GiftProgram.for_tenant(group.tenant)
    program.auto_accept_friends = False
    program.save()
    FakePersonalAdapter.reset()
    tasks.handle_friend_request(group.channel.pk, "u-moi-2")
    assert FakePersonalAdapter.friends_accepted == []
