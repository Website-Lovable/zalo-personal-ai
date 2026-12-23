"""Đợt 4 admin UI: settings groups, operator monitor, mobile responsive."""

import pytest

from tests.factories import ChannelFactory, UserFactory

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def owner():
    return UserFactory(role="owner")


@pytest.fixture
def staff():
    return UserFactory(role="owner", is_staff=True)


def test_settings_page_has_groups(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/settings")
    expect(page.locator(".settings-group-title").first).to_be_visible()
    titles = page.locator(".settings-group-title").all_text_contents()
    assert "Trợ lý AI" in titles
    assert "Tài khoản & thanh toán" in titles
    assert "Kỹ thuật & tích hợp" in titles
    assert "Trợ giúp" in titles
    assert page.js_errors == []


def test_settings_rows_have_icons(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/settings")
    expect(page.locator(".settings-icon").first).to_be_visible()
    assert page.js_errors == []


def test_operator_monitor_tab_exists(ui, staff):
    page = ui(staff)
    page.goto(page.base + "#/operator")
    expect(page.locator("a[href='#/operator/monitor']")).to_be_visible()
    assert page.js_errors == []


def test_operator_monitor_loads(ui, staff):
    ChannelFactory(tenant=staff.tenant, status="disconnected", name="Broken")
    page = ui(staff)
    page.goto(page.base + "#/operator/monitor")
    expect(page.locator(".monitor-card").first).to_be_visible(timeout=5000)
    expect(page.locator(".value-tile").first).to_be_visible()
    assert page.js_errors == []
