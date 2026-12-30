"""Quản trị nền tảng › Bảng giá: the operator changes a price and the free-plan limit, and the
customer's screens follow."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Tenant
from apps.billing.models import PlatformSetting
from tests.factories import TenantFactory, UserFactory

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("mobile", [False, True])
def test_operator_changes_a_price_and_the_price_page_follows(ui, mobile):
    staff = UserFactory(role="owner", is_staff=True)
    page = ui(staff, mobile=mobile)
    page.goto(page.base + "#/operator/plans")
    pro = page.locator("#plan-edit-pro")
    expect(pro.locator("summary")).to_contain_text("499.000đ/tháng")
    pro.locator("summary").click()
    pro.locator("#plan_pro_price_vnd").fill("600000")
    pro.locator("#plan_pro_price_12").fill("6000000")
    pro.get_by_role("button", name="Lưu gói Pro").click()
    page.get_by_role("button", name="Lưu", exact=True).click()
    expect(page.locator("#plan-edit-pro summary")).to_contain_text("600.000đ/tháng")
    page.goto(page.base + "#/pricing")
    card = page.locator(".plan[data-plan=pro]")
    expect(card).to_contain_text("600.000đ")
    expect(card).to_contain_text("12 tháng 6.000.000đ")
    width = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert width <= 0 and page.js_errors == []


def test_free_month_is_switched_on_and_the_old_customer_is_untouched(ui):
    staff = UserFactory(role="owner", is_staff=True)
    page = ui(staff)
    page.goto(page.base + "#/operator/plans")
    page.fill("#cfg_free_days", "30")
    page.get_by_role("button", name="Lưu thời hạn miễn phí").click()
    page.get_by_role("button", name="Lưu", exact=True).click()
    expect(page.locator("#plan-edit-basic summary")).to_contain_text("miễn phí 30 ngày")
    row = PlatformSetting.load()
    assert row.free_days == 30 and row.free_existing_since is None


def test_customer_past_the_free_month_is_told_why_the_ai_stopped(ui):
    customer = UserFactory(tenant=TenantFactory(), role="owner")
    PlatformSetting.objects.create(
        pk=1, free_days=30, free_since=timezone.now() - timedelta(days=60)
    )
    Tenant.objects.filter(pk=customer.tenant_id).update(
        created_at=timezone.now() - timedelta(days=40)
    )
    page = ui(customer)
    expect(page.locator("#free-banner")).to_contain_text("AI đang tạm dừng")
    page.goto(page.base + "#/plan")
    expect(page.locator("#free-card")).to_contain_text("Đã hết thời gian dùng miễn phí")
    assert page.js_errors == []
