"""Tổng kiểm thử trước thương mại (24/12/2026):
what a new or paying customer does in the browser."""

import pytest
from django.utils import timezone

from tests.factories import ChannelFactory, TenantFactory, UserFactory, grant_channel

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)

PASSWORD = "S3cure-pass-123"


def _tenant(tier="basic"):
    tenant = TenantFactory(subscription_tier=tier)
    channel = ChannelFactory(
        tenant=tenant, name="Kênh chính", status="active", connected_at=timezone.now()
    )
    return tenant, channel


def test_paying_customer_downloads_the_csv_report(ui):
    tenant, _ = _tenant("pro")
    page = ui(UserFactory(tenant=tenant, role="owner"))
    page.goto(page.base + "#/analytics")
    with page.expect_download() as info:
        page.click("#export-csv")
    assert info.value.suggested_filename.endswith(".csv")
    with open(info.value.path(), encoding="utf-8-sig") as fh:
        assert "," in fh.readline()
    assert page.js_errors == []


@pytest.mark.parametrize("mobile", [False, True])
def test_owner_starts_the_trial_and_always_sees_when_it_ends(ui, settings, mobile):
    settings.SIGNUP_TRIAL_DAYS = 14
    tenant, _ = _tenant()
    page = ui(UserFactory(tenant=tenant, role="owner"), mobile=mobile)
    page.goto(page.base + "#/plan")
    page.click("#trial-start")
    if page.locator("dialog[open] button.primary").count():
        page.click("dialog[open] button.primary")
    expect(page.locator("#trial-card")).to_contain_text("Bạn đang dùng thử", timeout=10000)
    tenant.refresh_from_db()
    assert tenant.subscription_tier == "pro"
    page.goto(page.base + "#/")
    expect(page.locator("#trial-banner")).to_contain_text("không trừ tiền", timeout=10000)
    assert page.js_errors == []


def test_anyone_can_change_their_own_password_and_stay_signed_in(ui):
    tenant, _ = _tenant()
    user = UserFactory(tenant=tenant, role="viewer")
    page = ui(user)
    page.goto(page.base + "#/settings/account")
    page.click("#change-password summary")
    page.fill("#cp_old", PASSWORD)
    page.fill("#cp_new", "Mat-khau-moi-789")
    page.fill("#cp_again", "Mat-khau-moi-789")
    page.click("#change-password button[type=submit]")
    expect(page.locator(".toast")).to_contain_text("mật khẩu", timeout=10000)
    user.refresh_from_db()
    assert user.check_password("Mat-khau-moi-789")
    page.reload()
    expect(page.locator("nav.nav")).to_be_visible(timeout=10000)


def test_own_name_is_saved_in_reading_order(ui):
    tenant, _ = _tenant()
    user = UserFactory(tenant=tenant, role="staff")
    page = ui(user)
    page.goto(page.base + "#/settings/account")
    page.fill("#me_name", "Trần Thị Lan")
    page.click("#my-profile button[type=submit]")
    expect(page.locator(".toast")).to_contain_text("Đã lưu", timeout=10000)
    user.refresh_from_db()
    assert user.get_full_name() == "Trần Thị Lan"
    expect(page.locator("#me_name")).to_have_value("Trần Thị Lan")


@pytest.mark.parametrize(
    ("role", "route"),
    [
        ("viewer", "settings/staff"),
        ("staff", "settings/kpi"),
        ("staff", "analytics"),
        ("team_lead", "channels/connect"),
        ("owner", "operator"),
    ],
)
def test_page_of_another_role_explains_itself(ui, role, route):
    tenant, channel = _tenant()
    user = UserFactory(tenant=tenant, role=role)
    grant_channel(user, channel)
    page = ui(user)
    page.goto(page.base + "#/" + route)
    expect(page.locator("#no-access")).to_be_visible(timeout=10000)
    assert page.js_errors == []


def test_spacing_set_from_script_is_not_dropped_by_the_csp(ui):
    tenant, _ = _tenant()
    page = ui(UserFactory(tenant=tenant, role="owner", is_staff=True))
    blocked = []
    page.on("console", lambda m: blocked.append(m.text) if "Content Security" in m.text else None)
    page.goto(page.base + "#/operator/monitor")
    row = page.locator('main .row[style*="gap"]').first
    expect(row).to_be_attached(timeout=10000)
    assert row.evaluate("e => getComputedStyle(e).columnGap").endswith("px")
    assert blocked == []


def test_sign_in_with_the_email_address(browser, live_server):
    tenant, _ = _tenant()
    UserFactory(tenant=tenant, role="owner", username="shoplan", email="lan@shop.test")
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto(live_server.url + "/app/#/")
    page.fill("#username", "Lan@Shop.test")
    page.fill("#password", PASSWORD)
    page.click("button[type=submit]")
    expect(page.locator("nav.nav")).to_be_visible(timeout=10000)
    ctx.close()


def test_register_page_links_to_terms_and_privacy(browser, live_server, settings):
    settings.SELF_SIGNUP_ENABLED = True
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    page.goto(live_server.url + "/app/#/register")
    page.wait_for_selector("#su_terms")
    for path, title in (("/dieu-khoan/", "Điều khoản"), ("/bao-mat/", "bảo mật")):
        assert page.locator(f'a[href="{path}"]').count() >= 1
        other = ctx.new_page()
        assert other.goto(live_server.url + path).status == 200
        expect(other.locator("h1")).to_contain_text(title)
        assert other.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        other.close()
    ctx.close()


def test_phone_shows_the_whole_page_title_and_still_offers_sign_out(ui):
    tenant, _ = _tenant()
    page = ui(UserFactory(tenant=tenant, role="owner"), mobile=True)
    page.goto(page.base + "#/plan")
    title = page.locator(".topbar h1")
    expect(title).to_have_text("Gói và thanh toán", timeout=10000)
    fits = "e => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight + 1"
    assert title.evaluate(fits)
    page.goto(page.base + "#/more")
    page.click("#more-logout")
    expect(page.locator("#username")).to_be_visible(timeout=10000)
