"""Đợt 3 admin UI: nick line on contacts and leads, the "Gói và thanh toán" page."""

import pytest
from django.utils import timezone

from apps.integrations.crs.models import CRSLead
from tests.factories import ChannelFactory, ContactFactory, UserFactory

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def owner():
    user = UserFactory(role="owner")
    channel = ChannelFactory(
        tenant=user.tenant,
        status="active",
        name="Nick quản trị",
        config={"account_phone": "0983581369", "zalo_display_name": "Thầy Sơn"},
        channel_type="zalo_personal",
    )
    contact = ContactFactory(channel=channel, display_name="Khách thật")
    CRSLead.objects.create(
        tenant=user.tenant,
        channel=channel,
        contact=contact,
        phone="0901234567",
        full_name="Lan",
        captured_at=timezone.now(),
    )
    return user


def test_contact_row_shows_the_nick(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/contacts")
    expect(page.locator(".list-item").first).to_contain_text("Qua nick: Thầy Sơn · 0983 *** 369")
    assert page.js_errors == []


def test_lead_row_shows_the_nick(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/leads")
    expect(page.locator(".lead").first).to_contain_text("Qua nick: Thầy Sơn · 0983 *** 369")
    assert page.js_errors == []


def test_plan_bar_opens_the_plan_page_with_comparison(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/")
    page.click("#plan-bar")
    page.wait_for_url("**#/plan")
    expect(page.locator("#plan-current")).to_contain_text("Base")
    expect(page.locator("table.plan-compare")).to_contain_text("Nhóm Zalo bật trợ lý")
    expect(page.locator("table.plan-compare")).to_contain_text("Không giới hạn")
    expect(page.locator("#plan-cards .plan")).to_have_count(3)
    assert page.js_errors == []


def test_account_page_links_to_plan_page(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/settings/account")
    page.click("#plan-link")
    page.wait_for_url("**#/plan")
