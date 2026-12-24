"""Đợt 2 admin UI: "Cần làm ngay" first on Hôm nay, demo switch, plan bar, nick line in the inbox,
locked CSV export on the Base plan."""

import pytest

from tests.factories import (
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    MessageFactory,
    UserFactory,
)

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
    MessageFactory(conversation=ConversationFactory(contact=contact))
    demo_contact = ContactFactory(channel=channel, display_name="Khách demo", data_origin="demo")
    MessageFactory(
        conversation=ConversationFactory(contact=demo_contact, data_origin="demo"),
        data_origin="demo",
    )
    return user


def test_today_puts_work_first_and_hides_demo_until_switched(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/")
    expect(page.locator("#today-now")).to_be_visible()
    # It is the first block of the page, above the setup card.
    assert page.evaluate(
        "document.getElementById('today-now').nextElementSibling.id === 'start-card'"
        " || document.getElementById('today-now').previousElementSibling === null"
    )
    expect(page.locator("#demo-notice")).to_have_count(0)
    page.click("#show-demo")
    expect(page.locator("#demo-notice")).to_be_visible()
    page.click("#show-demo")
    expect(page.locator("#demo-notice")).to_have_count(0)
    assert page.js_errors == []


def test_plan_bar_is_in_the_header(ui, owner):
    page = ui(owner)
    expect(page.locator("#plan-bar")).to_contain_text("Base")
    expect(page.locator("#plan-bar")).to_have_attribute(
        "title", __import__("re").compile("Gói Base")
    )


def test_inbox_row_shows_the_nick(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/conversations")
    row = page.locator(".inbox-row").first
    expect(row).to_contain_text("Qua nick: Thầy Sơn · 0983 *** 369")
    expect(page.locator(".inbox-row")).to_have_count(1)  # the demo conversation is hidden
    assert page.js_errors == []


def test_csv_export_is_locked_on_base(ui, owner):
    """Khóa thì vẫn hiện ra là khóa. Đợt B (24/12) đổi cách nói lý do: nút không còn
    ``disabled`` + tooltip (điện thoại không có hover, bấm vào không ra gì) mà bấm được và mở
    hộp thoại giải thích — ca kiểm lý do đầy đủ nằm ở tests/ui/test_rules_money_ui.py."""
    page = ui(owner)
    page.goto(page.base + "#/analytics")
    btn = page.locator("#export-locked")
    expect(btn).to_be_visible()
    expect(btn).to_contain_text("🔒")
    assert "gói Pro" in btn.get_attribute("aria-label")
