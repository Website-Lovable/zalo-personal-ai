"""Trang "Nhóm Zalo": ba mục (Tin chờ duyệt / Nhóm / Quà tặng), mỗi nhóm một dòng thu gọn."""

import os
import secrets
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.channels.models import Channel
from apps.gifts.models import GiftItem, GiftPost, GiftPostItem, GiftProgram
from apps.gifts.rotation import week_start
from apps.groups.models import GroupMessage, GroupReplyDraft, GroupStatus, ZaloGroup
from tests.factories import ChannelFactory, UserFactory

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)

SHOTS = os.environ.get("GROUPS_UI_SHOTS")  # directory to drop screenshots into (manual review)


@pytest.fixture
def owner():
    owner = UserFactory(role="owner")
    channel = ChannelFactory(tenant=owner.tenant, channel_type="zalo_personal", status="active")
    for n in range(30):
        group = ZaloGroup.objects.create(
            tenant=owner.tenant,
            channel=channel,
            zalo_group_id=f"g{n}",
            name=f"Nhóm học viên số {n}",
            status=GroupStatus.ACTIVE if n < 5 else GroupStatus.OFF,
            auto_send=n < 3,
            member_count=20 + n,
        )
        if n == 0:
            message = GroupMessage.objects.create(
                tenant=owner.tenant,
                group=group,
                direction=GroupMessage.Direction.INBOUND,
                zalo_msg_id="m1",
                text="Học phí bao nhiêu ạ?",
                mentions_me=True,
                idempotency_key="ui:m1",
                zalo_timestamp=timezone.now(),
            )
            GroupReplyDraft.objects.create(
                tenant=owner.tenant,
                group=group,
                trigger_message=message,
                draft_text="Học phí là 2 triệu em nhé.",
            )
    GiftProgram.for_tenant(owner.tenant)
    monday = week_start(timezone.localdate()) + timedelta(days=7)
    for slot, dept in (("tue", "Marketing"), ("thu", "Nhân sự"), ("sat", "Kinh doanh")):
        gift = GiftItem.objects.create(
            tenant=owner.tenant, code=f"G-{slot}", title=f"Quà {dept}", department=dept
        )
        post = GiftPost.objects.create(
            tenant=owner.tenant,
            week_start=monday,
            slot=slot,
            approval_token=secrets.token_urlsafe(32),
        )
        GiftPostItem.objects.create(
            tenant=owner.tenant,
            post=post,
            gift=gift,
            department=dept,
            post_text=f"Quà AI 9h · Dành cho phòng {dept}\nAnh chị reply chữ QUÀ nhé.",
        )
    return owner


@pytest.mark.parametrize("mobile", [False, True])
def test_groups_page_tabs_collapsed_rows_and_gifts(ui, owner, mobile):
    page = ui(owner, mobile=mobile)
    page.goto(page.base + "#/groups")
    tabs = page.locator('[aria-label="Mục của trang Nhóm Zalo"] button')
    expect(tabs).to_have_count(3)
    # Default tab: only the reply drafts; no group list and no gift programme on the page.
    expect(page.locator("details.group-row")).to_have_count(0)
    expect(page.locator("#gift-programme")).to_have_count(0)
    if SHOTS:
        page.screenshot(path=f"{SHOTS}/drafts-{'m' if mobile else 'd'}.png", full_page=True)

    tabs.nth(1).click()
    rows = page.locator("details.group-row")
    expect(rows.first).to_be_visible()
    # Collapsed by default: one line per group, details hidden until clicked.
    assert rows.first.get_attribute("open") is None
    rows.first.locator("summary").click()
    expect(rows.first.get_by_text("Xem tin của nhóm")).to_be_visible()
    page.get_by_role("button", name="Đang chạy (5)").click()
    expect(page.locator("details.group-row")).to_have_count(5)
    if SHOTS:
        page.screenshot(path=f"{SHOTS}/groups-{'m' if mobile else 'd'}.png", full_page=True)

    tabs.nth(2).click()
    expect(page.locator("#gift-programme")).to_be_visible()
    expect(page.locator("#gift-programme details.fold", has_text="Quà AI 9h")).to_have_count(3)
    if SHOTS:
        page.screenshot(path=f"{SHOTS}/gifts-{'m' if mobile else 'd'}.png", full_page=True)
    assert page.js_errors == []


@pytest.fixture
def owner_without_gift_schedule():
    """Chủ tài khoản có chương trình quà nhưng chưa soạn lịch tuần sau."""
    owner = UserFactory(role="owner")
    GiftProgram.for_tenant(owner.tenant)
    return owner


def _tabs(page):
    return page.locator('[aria-label="Mục của trang Nhóm Zalo"] button')


def test_cho_duyet_chi_xuat_hien_mot_cho_tren_moi_man(ui, owner):
    """Chữ "chờ duyệt" trước đây in 4 chỗ cùng một màn với 3 nghĩa khác nhau."""
    page = ui(owner)
    page.goto(page.base + "#/groups")
    # Mục "Tin trả lời": chỉ nhãn lọc "Chờ duyệt (1)" được nói chữ đó.
    expect(_tabs(page).first).to_contain_text("Tin trả lời")
    expect(page.locator('[aria-label="Mục của trang Nhóm Zalo"] .badge')).to_have_text("1")
    expect(page.locator(".group-strip")).to_have_count(0)
    assert page.inner_text("main").lower().count("chờ duyệt") == 1
    # Từng tin không in lại trạng thái, vì cả danh sách đã lọc sẵn theo trạng thái.
    expect(page.locator("#group-drafts .card .chip")).to_have_count(0)

    # Mục "Nhóm": chỉ cái nút dẫn sang tin của nhóm được nói chữ đó.
    _tabs(page).nth(1).click()
    expect(page.locator("details.group-row").first).to_be_visible()
    assert page.inner_text("main").lower().count("chờ duyệt") == 1
    assert page.js_errors == []


def test_nhan_trang_thai_nhom_khong_con_trong_nhu_nut_bam(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/groups")
    _tabs(page).nth(1).click()
    rows = page.locator("details.group-row")
    expect(rows.first).to_be_visible()
    # Nhãn chế độ là chữ có chấm màu, không phải nút: không bấm được, không viền viên thuốc.
    labels = page.locator("details.group-row > summary .state-dot")
    expect(labels.first).to_be_visible()
    for text in labels.all_inner_texts():
        assert text in {"Tự động gửi", "Duyệt tay", "Chưa bật", "Tạm dừng", "Bị mời ra"}
    assert page.locator("details.group-row > summary .chip").count() == 0
    assert page.js_errors == []


def test_nut_duyet_qua_chi_sang_khi_co_bai_de_duyet(ui, owner, owner_without_gift_schedule):
    # Chưa soạn lịch tuần sau: nút Duyệt mờ và nói rõ lý do ngay trên màn hình.
    page = ui(owner_without_gift_schedule)
    page.goto(page.base + "#/groups")
    _tabs(page).nth(2).click()
    expect(page.locator("#gift-programme")).to_be_visible()
    approve = page.get_by_role("button", name="Duyệt bài tuần sau")
    expect(approve).to_be_disabled()
    expect(page.get_by_text("Lịch tuần sau chưa soạn", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="Soạn lịch tuần sau")).to_be_enabled()

    # Đã có 3 bài nháp của tuần sau: nút Duyệt sáng và nói rõ duyệt mấy bài.
    page2 = ui(owner)
    page2.goto(page2.base + "#/groups")
    _tabs(page2).nth(2).click()
    expect(page2.get_by_role("button", name="Duyệt 3 bài tuần sau")).to_be_enabled()
    expect(page2.get_by_role("button", name="Soạn lịch tuần sau")).to_be_disabled()
    assert page.js_errors == [] and page2.js_errors == []


def test_nhom_hien_nhan_vai_tro_nick(ui, owner):
    """Nhãn "Nick quản trị"/"Nick trợ lý (khách)" phải thấy ở trang Nhóm như các trang khác
    (Kênh Zalo, Liên hệ, Hội thoại) — bị rớt mất khi gộp nhánh máy live (PR #105)."""
    Channel.objects.filter(tenant=owner.tenant).update(
        config={"speak_as": "consultant", "zalo_display_name": "Tro Ly Sonai"}
    )
    page = ui(owner)
    page.goto(page.base + "#/groups")
    _tabs(page).nth(1).click()
    row = page.locator("details.group-row").first
    expect(row).to_be_visible()
    row.locator("summary").click()  # the nick label sits in the row's body, open by clicking it
    expect(row.get_by_text("Nick trợ lý (khách)")).to_be_visible()
    assert page.js_errors == []
