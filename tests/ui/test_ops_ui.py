"""V6.0 GĐ4 admin UI: Sức khỏe hệ thống, cảnh báo khẩn, hạn mức gói, cài đặt 5 bước, thuật
ngữ, Quản trị nền tảng tách riêng."""

import pytest
from django.utils import timezone

from apps.ai_engine.models import OwnerProfile
from apps.ops.models import SystemHeartbeat, UrgentAlert
from tests.factories import (
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    MessageFactory,
    UserFactory,
)

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)

ROUTES = [
    "#/health",
    "#/settings/alerts",
    "#/start",
    "#/start?step=2",
    "#/start?step=3",
    "#/start?step=4",
    "#/start?step=5",
    "#/help/terms",
]


@pytest.fixture
def owner():
    user = UserFactory(role="owner")
    good = ChannelFactory(tenant=user.tenant, status="active", name="Kênh chính")
    MessageFactory(conversation=ConversationFactory(contact=ContactFactory(channel=good)))
    ChannelFactory(
        tenant=user.tenant, status="disconnected", name="Zalo phụ rớt", connected_at=timezone.now()
    )
    SystemHeartbeat.objects.create(name="backup", at=timezone.now())
    return user


def test_new_pages_open_without_script_errors(ui, owner):
    page = ui(owner)
    for route in ROUTES:
        page.goto(page.base + route)
        page.wait_for_selector("main")
        page.wait_for_timeout(250)
    assert page.js_errors == []


def test_health_page_shows_the_broken_channel_with_a_fix(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/health")
    row = page.locator(".health-row[data-level=bad]")
    expect(row).to_have_count(1)
    assert "Zalo phụ rớt" in row.inner_text()
    expect(row.get_by_role("link", name="quét lại mã QR")).to_be_visible()
    # Servers and backups are the platform's job: a customer gets one plain line about them.
    expect(page.locator("#health-service")).to_be_visible()
    expect(page.locator("#health-backup, #health-machines, #health-sidecar")).to_have_count(0)
    assert "Có sự cố" in page.locator("#health-summary").inner_text()


def test_today_shows_health_strip_and_menu_has_health(ui, owner):
    page = ui(owner)
    strip = page.locator("#health-strip")
    strip.wait_for()
    assert "Zalo phụ rớt" in strip.inner_text()
    assert "Sức khỏe hệ thống" in page.locator("nav.nav").inner_text()
    strip.click()
    page.wait_for_url("**#/health")


def test_quota_nudge_at_80_percent(ui, owner):
    # Base allows 2 channels; the owner already has 2 -> 100 %.
    page = ui(owner)
    nudge = page.locator("#quota-nudge")
    nudge.wait_for()
    assert "Nâng cấp lên Pro" in nudge.inner_text()
    page.goto(page.base + "#/health")
    expect(page.locator("#quota-card .quota-row[data-key=channels] .num")).to_have_text("2/2")


def test_wizard_applies_industry_template_and_moves_on(ui, owner):
    page = ui(owner)
    page.locator("#start-card").wait_for()
    page.goto(page.base + "#/start?step=1")
    page.locator(".template-card[data-industry=spa] button").click()
    page.wait_for_url("**#/start?step=2")
    expect(page.locator("#w_occupation")).to_have_value("Dịch vụ spa và làm đẹp")
    assert "Gợi ý nên viết (Spa / Làm đẹp)" in page.locator("main").inner_text()
    page.fill("#w_owner_name", "Hoa")
    page.get_by_role("button", name="Lưu và tiếp tục").click()
    page.wait_for_url("**#/start?step=3")
    profile = OwnerProfile.objects.get(tenant=owner.tenant)
    assert profile.owner_name == "Hoa" and profile.occupation == "Dịch vụ spa và làm đẹp"
    expect(page.locator(".steps li.done")).to_have_count(3)  # industry, profile, channel


def test_alert_settings_and_test_alert(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/settings/alerts")
    page.locator("#on_hot_lead").uncheck()
    page.get_by_role("button", name="Lưu cài đặt", exact=True).click()
    page.get_by_text("Đã lưu cài đặt cảnh báo.").wait_for()
    page.get_by_role("button", name="Gửi thử một cảnh báo").click()
    # Đợt C: gửi thử là một tin Zalo thật, nên phải xác nhận trước khi gửi.
    page.locator("dialog.dialog").get_by_role("button", name="Gửi thử", exact=True).click()
    page.get_by_text("Đã gửi cảnh báo thử.").wait_for()
    assert UrgentAlert.objects.filter(tenant=owner.tenant, title="Thử cảnh báo khẩn").exists()
    page.goto(page.base + "#/health")
    assert "Thử cảnh báo khẩn" in page.locator("#health-alerts").inner_text()


def test_glossary_search(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/help/terms")
    page.fill("#glossary-search", "qr")
    page.wait_for_timeout(300)
    items = page.locator(".glossary-item")
    assert items.count() >= 2
    assert all("QR" in t for t in items.all_inner_texts())
    page.fill("#glossary-search", "khong co tu nay")
    page.wait_for_timeout(300)
    expect(page.locator("#glossary-list .empty")).to_have_count(1)


def test_operator_area_is_separate_and_only_for_platform_staff(ui, owner):
    page = ui(owner)
    nav = page.locator("nav.nav").inner_text()
    assert "Quản trị nền tảng" not in nav
    page.goto(page.base + "#/settings")
    page.wait_for_timeout(200)
    assert "Operator" not in page.locator("main").inner_text()

    staff = UserFactory(tenant=owner.tenant, role="owner", is_staff=True)
    page = ui(staff)
    page.get_by_role("link", name="Quản trị nền tảng").click()
    # Thẻ trong Quản trị nền tảng tên đúng là "Sức khỏe" (operatorTabs), không phải
    # "Sức khỏe nền tảng".
    page.get_by_role("link", name="Sức khỏe", exact=True).click()
    page.wait_for_url("**#/operator/health")
    expect(page.locator("main")).to_contain_text("Zalo phụ rớt")
    assert page.js_errors == []
