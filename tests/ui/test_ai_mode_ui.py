"""Công tắc chế độ AI trên trang Kênh Zalo (24/12/2026): Tắt AI / Soạn nháp / Tự trả lời."""

import pytest
from django.utils import timezone

from tests.factories import ChannelFactory, UserFactory

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def owner():
    return UserFactory(role="owner")


def _channel(user, **kwargs):
    defaults = {"name": "Kênh của tôi", "status": "active", "connected_at": timezone.now()}
    return ChannelFactory(tenant=user.tenant, **{**defaults, **kwargs})


@pytest.mark.parametrize("mobile", [True, False])
def test_owner_switches_ai_off_and_on(ui, owner, mobile):
    ch = _channel(owner, mode="assist")
    other = _channel(owner, name="Trợ lý", mode="auto")
    page = ui(owner, mobile=mobile)
    page.goto(page.base + "#/channels")
    box = page.locator(f"#ai-mode-{ch.pk}")
    expect(box.get_by_role("button", name="Soạn nháp")).to_have_attribute("aria-pressed", "true")

    box.get_by_role("button", name="Tắt AI").click()
    expect(box.get_by_role("button", name="Tắt AI")).to_have_attribute("aria-pressed", "true")
    expect(box).to_contain_text("không soạn nháp")
    ch.refresh_from_db()
    assert ch.mode == "off"

    # Turning on automatic replies asks first; "Hủy" changes nothing.
    box.get_by_role("button", name="Tự trả lời").click()
    page.get_by_role("button", name="Hủy").click()
    ch.refresh_from_db()
    assert ch.mode == "off"
    box.get_by_role("button", name="Tự trả lời").click()
    page.get_by_role("button", name="Bật tự trả lời").click()
    expect(box.get_by_role("button", name="Tự trả lời")).to_have_attribute("aria-pressed", "true")
    ch.refresh_from_db()
    other.refresh_from_db()
    assert ch.mode == "auto" and other.mode == "auto"
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert page.js_errors == []


def test_admin_cannot_switch_back_on(ui, owner):
    ch = _channel(owner, mode="off")
    page = ui(UserFactory(role="admin", tenant=owner.tenant))
    page.goto(page.base + "#/channels")
    box = page.locator(f"#ai-mode-{ch.pk}")
    expect(box).to_contain_text("Chỉ chủ tài khoản bật lại được")
    expect(box.get_by_role("button", name="Tự trả lời")).to_be_disabled()
    expect(box.get_by_role("button", name="Soạn nháp")).to_be_disabled()
    assert page.js_errors == []


def test_viewer_sees_the_mode_but_no_switch(ui, owner):
    ch = _channel(owner, mode="off")
    page = ui(UserFactory(role="viewer", tenant=owner.tenant))
    page.goto(page.base + "#/channels")
    expect(page.locator("article.card .chip", has_text="Tắt AI")).to_be_visible()
    expect(page.locator(f"#ai-mode-{ch.pk}")).to_have_count(0)
