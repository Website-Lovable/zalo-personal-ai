"""Referral page, the operator's "Thu tiền" tab and the signup form with a referral link."""

import pytest

from apps.billing.models import PlatformSetting, RevenueEntry
from tests.factories import UserFactory

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _on(settings):
    settings.SELF_SIGNUP_ENABLED = True
    PlatformSetting.objects.create(pk=1, affiliate_enabled=True)


def test_owner_gets_a_code_and_saves_payout_details(ui):
    page = ui(UserFactory(role="owner"), mobile=True)
    page.goto(page.base + "#/affiliate")
    page.click("#ref-get")
    expect(page.locator("#ref-link")).to_contain_text("/app/?ref=")
    for field, value in {
        "pe_name": "Nguyễn Văn A",
        "pe_tax": "001099012345",
        "pe_bank": "ACB",
        "pe_account": "123456789",
        "pe_holder": "NGUYEN VAN A",
    }.items():
        page.fill("#" + field, value)
    page.click("#payee-form button[type=submit]")
    expect(page.locator(".toast").first).to_contain_text("Đã lưu")
    assert page.js_errors == []


def test_referral_link_prefills_the_signup_form(ui, browser, live_server):
    context = browser.new_context()
    page = context.new_page()
    page.goto(live_server.url + "/app/?ref=abcdefg#/register")
    expect(page.locator("#su_ref")).to_have_value("ABCDEFG")
    expect(page.locator("#su_ref")).to_be_visible()
    context.close()


def test_operator_gives_a_plan_and_records_money(ui):
    staff = UserFactory(role="owner", is_staff=True)
    customer = UserFactory(role="owner").tenant
    page = ui(staff)
    page.goto(page.base + "#/operator")
    page.click(f"[aria-label='Ghi thu tiền của {customer.name}']")
    page.fill("#pay_amount", "499000")
    page.fill("#pay_note", "CK ACB")
    page.click("dialog button[type=submit]")
    expect(page.locator(".toast").filter(has_text="Đã ghi thu")).to_be_visible()
    page.wait_for_load_state("networkidle")  # the list is redrawing itself
    page.goto(page.base + "#/operator/money")
    expect(page.locator("#op-revenue")).to_contain_text("499.000đ")
    expect(page.locator("#op-commissions")).to_contain_text("Đến hạn")
    page.fill("#cfg_trial_days", "21")
    page.click("#op-platform button[type=submit]")
    expect(page.locator("#cfg_trial_days")).to_have_value("21")
    assert RevenueEntry.objects.get().tenant_id == customer.pk
    assert page.js_errors == []
