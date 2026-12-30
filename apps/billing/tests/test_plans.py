"""Operator-editable price list and the time limit on the free plan."""

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Tenant, User
from apps.billing import free_period, services
from apps.billing.models import PlanConfig, PlatformSetting
from apps.billing.plans import update_plan
from common.limits import get_limits, plan_catalog, price_for, price_vnd
from conftest import auth_client

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff_client(db):
    staff = User.objects.create_user(username="operator", password="x" * 12, is_staff=True)
    client = APIClient()
    client.force_authenticate(staff)
    return client


def paid(tenant, tier="pro", days=20, **extra):
    until = (timezone.now() + timedelta(days=days)).isoformat()
    tenant.subscription_tier = tier
    tenant.settings = {"billing": {"plan": tier, "paid_until": until, "auto_expire": True, **extra}}
    tenant.save()
    return tenant


def plan(code):
    return next(p for p in plan_catalog() if p["code"] == code)


def age(tenant, days):
    Tenant.objects.filter(pk=tenant.pk).update(created_at=timezone.now() - timedelta(days=days))
    tenant.refresh_from_db()
    return tenant


def limit_free(days=30, since_days_ago=100, existing=False):
    row = PlatformSetting.load()
    now = timezone.now()
    row.free_days = days
    row.free_since = now - timedelta(days=since_days_ago)
    row.free_existing_since = now if existing else None
    row.save()
    return row


# --- Price list ----------------------------------------------------------------------------


def test_defaults_are_today_s_numbers():
    assert price_vnd("basic") == 0
    assert price_vnd("pro") == 499_000
    assert price_for("enterprise", 12) == 1_199_000 * 12
    assert plan("basic")["limits"]["max_channels"] == 2
    assert plan("basic")["limits"]["max_users"] == 5
    assert plan("basic")["limits"]["max_contacts"] == 500
    assert plan("basic")["compare"]["max_groups"] == 1
    assert plan("pro")["compare"]["max_groups"] == 5
    assert plan("enterprise")["compare"]["max_groups"] is None


def test_operator_change_reaches_price_page_checkout_and_limits(staff_client, tenant_a):
    res = staff_client.patch(
        "/api/operator/plans/pro/",
        {
            "price_vnd": 600_000,
            "period_prices": {"12": 6_000_000, "3": None},
            "max_channels": 7,
            "max_ai_turns_month": None,
            "features": ["Tặng 1 buổi hướng dẫn"],
        },
        format="json",
    )
    assert res.status_code == 200, res.data
    public = APIClient().get("/api/auth/plans/").json()
    pro = next(p for p in public["plans"] if p["code"] == "pro")
    assert pro["price_vnd"] == 600_000
    assert pro["month_prices"] == {
        "1": 600_000,
        "3": 1_800_000,
        "6": 3_600_000,
        "12": 6_000_000,
    }
    assert pro["features"] == ["Tặng 1 buổi hướng dẫn"]
    assert pro["limits"]["max_ai_turns_month"] is None
    assert services._validate_order(tenant_a, "pro", 12) == 6_000_000
    tenant_a.subscription_tier = "pro"
    assert get_limits(tenant_a)["max_channels"] == 7
    landing = APIClient().get("/landing/").content.decode()
    assert "600.000đ" in landing and "12 tháng 6.000.000đ" in landing
    assert "7 kênh Zalo" in landing


def test_only_differences_from_the_defaults_are_stored(staff_client):
    staff_client.patch(
        "/api/operator/plans/pro/",
        {"price_vnd": 499_000, "max_channels": 11},
        format="json",
    )
    assert PlanConfig.objects.get(tier="pro").values == {"max_channels": 11}


def test_base_never_gets_a_price(staff_client):
    res = staff_client.patch(
        "/api/operator/plans/basic/", {"price_vnd": 99_000, "max_users": 3}, format="json"
    )
    assert res.status_code == 200
    assert price_vnd("basic") == 0 and plan("basic")["limits"]["max_users"] == 3


@pytest.mark.parametrize(
    "body",
    [{"price_vnd": 0}, {"max_channels": 0}, {"period_prices": {"5": 10_000}}],
)
def test_bad_values_are_refused(staff_client, body):
    res = staff_client.patch("/api/operator/plans/pro/", body, format="json")
    assert res.status_code == 400
    assert not PlanConfig.objects.filter(tier="pro").exclude(values={}).exists()


def test_unknown_tier_is_404(staff_client):
    assert staff_client.patch("/api/operator/plans/vip/", {}, format="json").status_code == 404


def test_customers_cannot_touch_the_price_list(owner_a):
    client = auth_client(owner_a)
    assert client.get("/api/operator/plans/").status_code == 403
    assert client.patch("/api/operator/plans/pro/", {}, format="json").status_code == 403
    assert client.patch("/api/operator/settings/", {"free_days": 1}).status_code == 403


# --- Customers who already paid ------------------------------------------------------------


def test_paid_customer_keeps_old_terms_until_the_period_ends(tenant_a, tenant_b):
    paid(tenant_a, days=20)
    update_plan("pro", {"max_channels": 3, "max_groups": 1, "max_users": 50, "price_vnd": 900_000})
    tenant_a.refresh_from_db()
    limits = get_limits(tenant_a)
    assert limits["max_channels"] == 10 and limits["max_groups"] == 5  # what was bought
    assert limits["max_users"] == 50  # an improvement applies at once
    # A customer who was not inside a period gets the new terms, and keeps none of A's.
    tenant_b.subscription_tier = "basic"
    assert "locked" not in (tenant_b.settings or {}).get("billing", {})
    after = timezone.now() + timedelta(days=30)
    from common.limits import active_lock

    assert active_lock(tenant_a, after) is None


def test_second_change_keeps_the_first_promise(tenant_a):
    paid(tenant_a)
    update_plan("pro", {"max_channels": 8})
    update_plan("pro", {"max_channels": 2})
    tenant_a.refresh_from_db()
    assert get_limits(tenant_a)["max_channels"] == 10


def test_unlimited_bought_stays_unlimited(tenant_a):
    paid(tenant_a, tier="enterprise")
    update_plan("enterprise", {"max_groups": 2})
    tenant_a.refresh_from_db()
    assert get_limits(tenant_a)["max_groups"] is None


def test_trial_is_not_a_paid_promise(tenant_a):
    paid(tenant_a, trial=True)
    update_plan("pro", {"max_channels": 3})
    tenant_a.refresh_from_db()
    assert get_limits(tenant_a)["max_channels"] == 3


def test_tier_set_by_hand_keeps_terms_while_it_stays(tenant_a):
    tenant_a.subscription_tier = "pro"
    tenant_a.save()
    update_plan("pro", {"max_channels": 3})
    tenant_a.refresh_from_db()
    assert get_limits(tenant_a)["max_channels"] == 10


def test_upgrade_counts_the_old_plan_at_the_price_paid(tenant_a):
    paid(tenant_a, days=30)
    before = services.carried_days(tenant_a, "enterprise")
    update_plan("pro", {"price_vnd": 100_000})
    tenant_a.refresh_from_db()
    assert services.carried_days(tenant_a, "enterprise") == before > 0


def test_a_new_period_is_bought_on_new_terms(tenant_a, owner_a):
    paid(tenant_a, days=-1)  # over, but still in the grace days
    update_plan("pro", {"max_channels": 3})
    tenant_a.refresh_from_db()
    services.record_manual_payment(
        tenant_a, tier="pro", months=1, amount_vnd=499_000, note="ck", actor=owner_a
    )
    tenant_a.refresh_from_db()
    assert get_limits(tenant_a)["max_channels"] == 3


# --- Free plan with an end date -------------------------------------------------------------


def test_no_limit_by_default(tenant_a):
    age(tenant_a, 4000)
    assert free_period.state(tenant_a) is None
    assert not free_period.is_over(tenant_a)


def test_free_time_runs_out_and_buying_lifts_it(tenant_a):
    limit_free()
    age(tenant_a, 31)
    assert free_period.is_over(tenant_a)
    assert free_period.state(tenant_a)["ended"] is True
    # Buying a plan lifts it at once.
    paid(tenant_a)
    assert not free_period.is_over(tenant_a)
    assert free_period.state(tenant_a) is None


def test_within_the_free_month_nothing_happens(tenant_a):
    limit_free()
    age(tenant_a, 29)
    assert free_period.state(tenant_a) == {
        "ends_at": free_period.window_end(tenant_a).isoformat(),
        "ended": False,
        "days_left": 1,
    }


def test_older_accounts_are_left_alone_unless_opted_in(tenant_a):
    age(tenant_a, 400)
    limit_free(since_days_ago=1)
    assert free_period.window_end(tenant_a) is None
    limit_free(since_days_ago=1, existing=True)
    assert not free_period.is_over(tenant_a)  # their month starts when they are opted in
    assert free_period.is_over(tenant_a, timezone.now() + timedelta(days=31))


def test_operator_s_own_tenant_is_exempt(tenant_a):
    User.objects.create_user(username="boss", password="x" * 12, tenant=tenant_a, is_staff=True)
    limit_free()
    age(tenant_a, 90)
    assert not free_period.is_over(tenant_a)


def test_operator_switches_the_limit_on_and_off(staff_client, tenant_a):
    age(tenant_a, 90)
    res = staff_client.patch(
        "/api/operator/settings/", {"free_days": 30, "free_for_existing": False}, format="json"
    )
    assert res.data["free_days"] == 30 and res.data["free_for_existing"] is False
    assert free_period.window_end(tenant_a) is None
    public = APIClient().get("/api/auth/plans/").json()
    assert public["free_days"] == 30
    assert next(p for p in public["plans"] if p["code"] == "basic")["price_label"] == (
        "Miễn phí 30 ngày"
    )
    assert "trong 30 ngày" in APIClient().get("/dieu-khoan/").content.decode()
    res = staff_client.patch("/api/operator/settings/", {"free_days": None}, format="json")
    assert res.data["free_days"] is None
    assert PlatformSetting.load().free_since is None


def test_cutting_people_off_needs_a_second_yes(staff_client, tenant_a):
    limit_free(days=60, since_days_ago=50)
    age(tenant_a, 45)
    res = staff_client.patch("/api/operator/settings/", {"free_days": 30}, format="json")
    assert res.status_code == 409 and res.data["code"] == "confirm_pause"
    assert PlatformSetting.load().free_days == 60
    res = staff_client.patch(
        "/api/operator/settings/", {"free_days": 30, "confirm_pause": True}, format="json"
    )
    assert res.status_code == 200 and PlatformSetting.load().free_days == 30


def test_owner_is_told_before_and_once_at_the_end(tenant_a, owner_a, settings):
    owner_a.email = "owner@a.test"
    owner_a.save()
    settings.PUBLIC_BASE_URL = "https://app.test"
    limit_free()
    age(tenant_a, 28)
    assert services.notify_free_period() == 1
    assert services.notify_free_period() == 0
    assert "Sắp hết thời gian dùng miễn phí" in mail.outbox[-1].subject
    later = timezone.now() + timedelta(days=5)
    assert services.notify_free_period(later) == 1
    assert services.notify_free_period(later) == 0
    assert "Đã hết thời gian dùng miễn phí" in mail.outbox[-1].subject


def test_billing_status_tells_only_the_own_tenant(owner_a, tenant_a, tenant_b):
    limit_free()
    age(tenant_a, 31)
    age(tenant_b, 1)
    res = auth_client(owner_a).get("/api/billing/status/")
    assert res.data["free_period"]["ended"] is True
