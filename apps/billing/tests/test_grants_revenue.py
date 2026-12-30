import csv
import importlib
import io
from datetime import timedelta

import pytest
from django.apps import apps as django_apps
from django.core import mail
from django.utils import timezone

from apps.billing import grants, services
from apps.billing.models import PaymentOrder, PlanGrant, RevenueEntry
from common.models import AuditLog
from conftest import auth_client
from tests.factories import TenantFactory, UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff(db):
    return UserFactory(tenant=None, is_staff=True)


@pytest.fixture
def op(staff):
    return auth_client(staff)


def give(client, tenant, tier="enterprise", ends_on=None, reason="Khách lớn dùng thử"):
    return client.post(
        f"/api/operator/tenants/{tenant.pk}/grant/",
        {"tier": tier, "ends_on": ends_on, "reason": reason},
        format="json",
    )


def pay(client, tenant, tier="pro", months=1, amount=499_000):
    return client.post(
        f"/api/operator/tenants/{tenant.pk}/payments/",
        {"tier": tier, "months": months, "amount_vnd": amount, "note": "CK ACB"},
        format="json",
    )


def on_paid_plan(tenant, tier="pro", days=20):
    until = timezone.now() + timedelta(days=days, minutes=5)
    tenant.subscription_tier = tier
    tenant.settings = {
        "billing": {"plan": tier, "paid_until": until.isoformat(), "auto_expire": True}
    }
    tenant.save()
    return until


def reload(tenant):
    tenant.refresh_from_db()
    return tenant


def end_of(tenant):
    return services.paid_until(reload(tenant))


# --- Gifts ---------------------------------------------------------------------------------


def test_gift_is_recorded_as_free_and_logged(op, staff, tenant_a):
    assert give(op, tenant_a).status_code == 201
    assert reload(tenant_a).subscription_tier == "enterprise"
    entry = RevenueEntry.objects.get()
    assert (entry.kind, entry.amount_vnd, entry.actor) == ("gift", 0, staff)
    assert AuditLog.objects.filter(action="tenant.plan_granted", tenant=tenant_a).exists()
    assert op.get("/api/operator/revenue/").data["summary"]["total_vnd"] == 0


def test_gift_needs_a_reason_and_a_future_date(op, tenant_a):
    assert give(op, tenant_a, reason=" ").status_code == 400
    assert give(op, tenant_a, ends_on="2020-01-01").status_code == 400
    assert reload(tenant_a).subscription_tier == "basic"


def test_gift_never_overwrites_a_paying_customer(op, tenant_a):
    on_paid_plan(tenant_a)
    response = give(op, tenant_a)
    assert response.status_code == 400 and "trả phí" in str(response.data)
    assert reload(tenant_a).subscription_tier == "pro"


def test_giving_the_same_plan_again_extends_it(op, tenant_a):
    soon = (timezone.localdate() + timedelta(days=5)).isoformat()
    later = (timezone.localdate() + timedelta(days=50)).isoformat()
    give(op, tenant_a, ends_on=soon)
    give(op, tenant_a, ends_on=later)
    grant = PlanGrant.objects.get()
    assert grant.extensions == 1 and end_of(tenant_a).date().isoformat() == later
    give(op, tenant_a, tier="pro")
    assert list(PlanGrant.objects.order_by("id").values_list("tier", "end_reason")) == [
        ("enterprise", "replaced"),
        ("pro", ""),
    ]
    assert len(op.get(f"/api/operator/tenants/{tenant_a.pk}/grant/").data["results"]) == 2


def test_revoke_goes_to_base_at_once(op, tenant_a):
    give(op, tenant_a)
    assert op.delete(f"/api/operator/tenants/{tenant_a.pk}/grant/").status_code == 204
    assert reload(tenant_a).subscription_tier == "basic"
    assert PlanGrant.objects.get().end_reason == "revoked"
    assert op.delete(f"/api/operator/tenants/{tenant_a.pk}/grant/").status_code == 400


def test_gift_ends_on_its_day_without_grace(op, owner_a, tenant_a):
    owner_a.email = "owner@a.test"
    owner_a.save()
    give(op, tenant_a, ends_on=(timezone.localdate() + timedelta(days=1)).isoformat())
    services.expire_paid_plans(end_of(tenant_a) + timedelta(minutes=1))
    assert reload(tenant_a).subscription_tier == "basic"
    assert PlanGrant.objects.get().end_reason == "expired"
    assert any("Gói được tặng đã hết hạn" in m.subject for m in mail.outbox)


def test_open_ended_gift_never_expires(op, tenant_a):
    give(op, tenant_a)
    services.expire_paid_plans(timezone.now() + timedelta(days=4000))
    assert reload(tenant_a).subscription_tier == "enterprise"


def test_buying_turns_an_open_ended_gift_into_a_paid_plan(op, owner_a, tenant_a):
    give(op, tenant_a, tier="pro")
    assert services.buy_state(reload(tenant_a), "pro") == services.BUY
    assert pay(op, tenant_a).status_code == 201
    info = reload(tenant_a).settings["billing"]
    assert info["gift"] is False and info["auto_expire"] is True
    assert end_of(tenant_a) - timezone.now() < timedelta(days=31)
    assert PlanGrant.objects.get().end_reason == "bought"


def test_setting_the_tier_by_hand_closes_the_gift(op, tenant_a):
    give(op, tenant_a)
    op.patch(f"/api/operator/tenants/{tenant_a.pk}/", {"tier": "basic"}, format="json")
    assert PlanGrant.objects.get().end_reason == "replaced"
    assert reload(tenant_a).settings["billing"]["gift"] is False


def test_customer_sees_the_gift(op, owner_a, tenant_a):
    give(op, tenant_a)
    data = auth_client(owner_a).get("/api/billing/status/").data
    assert data["gift"] == {"active": True, "ends_at": None}


# --- Upgrading keeps what was paid for -----------------------------------------------------


def test_upgrade_converts_the_days_left_by_price(op, owner_a, tenant_a):
    on_paid_plan(tenant_a, "pro", days=20)
    bonus = 20 * 499_000 // 1_199_000  # 8
    status = auth_client(owner_a).get("/api/billing/status/").data
    assert status["offers"]["enterprise"] == {"state": "buy", "carried_days": bonus}
    pay(op, tenant_a, tier="enterprise", amount=1_199_000)
    left = end_of(tenant_a) - timezone.now()
    assert timedelta(days=30 + bonus) - timedelta(hours=1) < left <= timedelta(days=30 + bonus)


def test_renewal_adds_after_the_running_period(op, tenant_a):
    until = on_paid_plan(tenant_a, "pro", days=20)
    pay(op, tenant_a)
    assert end_of(tenant_a) == until + timedelta(days=30)


def test_nothing_is_carried_from_a_gift(op, tenant_a):
    give(op, tenant_a, tier="pro", ends_on=(timezone.localdate() + timedelta(days=40)).isoformat())
    assert services.carried_days(reload(tenant_a), "enterprise") == 0


def test_buy_rule(tenant_a):
    assert services.buy_state(tenant_a, "pro") == "buy"
    on_paid_plan(tenant_a, "enterprise")
    assert services.buy_state(tenant_a, "pro") == "lower"
    assert services.buy_state(tenant_a, "enterprise") == "renew"
    tenant_a.settings = {}  # set by the operator by hand, no end date
    assert services.buy_state(tenant_a, "enterprise") == "no_expiry"


# --- Manual confirmation and the ledger ----------------------------------------------------


def _order(tenant, status="expired", code="ZA2612300000ABCDEF"):
    return PaymentOrder.objects.create(
        tenant=tenant,
        order_code=code,
        provider="sepay",
        sandbox=False,
        tier="pro",
        months=1,
        amount_vnd=499_000,
        status=status,
    )


def test_confirming_an_order_activates_the_plan_once(op, staff, owner_a, tenant_a):
    order = _order(tenant_a)
    url = f"/api/operator/payments/{order.order_code}/confirm/"
    assert op.post(url, {}, format="json").status_code == 400  # a note is required
    assert op.post(url, {"note": "Thấy tiền", "amount_vnd": 500_000}).status_code == 200
    assert op.post(url, {"note": "lần nữa"}).status_code == 400
    order.refresh_from_db()
    assert (order.status, order.confirmed_via) == ("paid", "manual")
    assert reload(tenant_a).subscription_tier == "pro"
    entry = RevenueEntry.objects.get()
    assert (entry.method, entry.amount_vnd, entry.actor, entry.kind) == (
        "manual",
        500_000,
        staff,
        "new",
    )


def test_ledger_kinds_survive_the_tenant(op, tenant_a):
    pay(op, tenant_a)
    pay(op, tenant_a)
    pay(op, tenant_a, tier="enterprise", amount=1_199_000)
    tenant_a.delete()
    kinds = list(RevenueEntry.objects.order_by("id").values_list("kind", "tenant_name"))
    assert kinds == [("new", "Tenant A"), ("renew", "Tenant A"), ("change", "Tenant A")]
    data = op.get("/api/operator/revenue/").data
    assert data["summary"]["total_vnd"] == 499_000 * 2 + 1_199_000


def test_export_is_safe_for_excel(op):
    tenant = TenantFactory(name="=HYPERLINK(1)")
    pay(op, tenant)
    response = op.get("/api/operator/revenue/export/")
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert rows[1][1] == "'=HYPERLINK(1)" and rows[1][5] == "499000"


def test_only_platform_staff_touch_money(owner_a, tenant_a, tenant_b):
    client = auth_client(owner_a)
    order = _order(tenant_b)
    assert give(client, tenant_b).status_code == 403
    assert pay(client, tenant_a).status_code == 403
    confirm = f"/api/operator/payments/{order.order_code}/confirm/"
    assert client.post(confirm, {"note": "x"}).status_code == 403
    assert client.get("/api/operator/revenue/").status_code == 403
    assert client.get("/api/operator/revenue/export/").status_code == 403
    assert not RevenueEntry.objects.exists()


def test_customer_cannot_pick_the_manual_provider(settings, owner_a):
    settings.SEPAY_ENABLED = True
    response = auth_client(owner_a).post(
        "/api/billing/checkout/", {"tier": "pro", "provider": "manual"}, format="json"
    )
    assert response.status_code == 400 and "provider" in str(response.data)


def test_backfill_writes_old_paid_orders_with_their_date(tenant_a):
    order = _order(tenant_a, status="paid")
    order.paid_at = timezone.now() - timedelta(days=9)
    order.save()
    migration = importlib.import_module("apps.billing.migrations.0006_backfill_revenue")
    migration.backfill(django_apps, None)
    migration.backfill(django_apps, None)
    entry = RevenueEntry.objects.get()
    assert entry.created_at == order.paid_at and entry.kind == "new"


def test_grant_module_refuses_unknown_tier(tenant_a, staff):
    with pytest.raises(grants.GrantError):
        grants.grant(tenant_a.pk, tier="basic", ends_at=None, reason="x", actor=staff)
