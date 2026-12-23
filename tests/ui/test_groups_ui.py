"""Trang "Nhóm Zalo": ba mục (Tin chờ duyệt / Nhóm / Quà tặng), mỗi nhóm một dòng thu gọn."""

import os
import secrets
from datetime import timedelta

import pytest
from django.utils import timezone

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
