from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing import onepay, services
from apps.billing.models import PaymentOrder
from common.models import AuditLog
from conftest import auth_client

pytestmark = pytest.mark.django_db

SECRET = onepay.SANDBOX_SECURE_SECRET


@pytest.fixture(autouse=True)
def _billing_on(settings, tenant_a, tenant_b, owner_a):
    owner_a.email = "owner@a.test"
    owner_a.save()
    settings.BILLING_ENABLED = True
    settings.ONEPAY_MODE = "sandbox"
    settings.ONEPAY_MERCHANT = ""
    settings.ONEPAY_ACCESS_CODE = ""
    settings.ONEPAY_SECURE_SECRET = ""
    settings.ONEPAY_PAYMENT_URL = ""
    settings.BILLING_SANDBOX_TENANTS = [tenant_a.slug, tenant_b.slug]
    settings.SIGNUP_NOTIFY_EMAILS = ["ops@example.com"]
    settings.PUBLIC_BASE_URL = "https://app.test"


def checkout(client, tier="pro", months=1):
    return client.post("/api/billing/checkout/", {"tier": tier, "months": months}, format="json")


def onepay_reply(order, code="0", **over):
    params = {
        "vpc_Command": "pay",
        "vpc_Locale": "vn",
        "vpc_CurrencyCode": "VND",
        "vpc_MerchTxnRef": order.order_code,
        "vpc_Merchant": onepay.SANDBOX_MERCHANT,
        "vpc_OrderInfo": order.order_code,
        "vpc_Amount": str(order.amount_vnd * 100),
        "vpc_TxnResponseCode": code,
        "vpc_TransactionNo": "1234567",
        "vpc_Message": "Approved",
    }
    params.update(over)
    params["vpc_SecureHash"] = onepay.sign(params, SECRET)
    return params


# --- Signing -----------------------------------------------------------------------------


def test_sign_known_vector():
    # Sorted vpc_ fields, raw values, HMAC-SHA256 with hex-decoded key, uppercase hex.
    import hashlib
    import hmac

    params = {"vpc_B": "2", "vpc_A": "x y", "Title": "ignored", "user_x": "1", "vpc_C": ""}
    expected = (
        hmac.new(bytes.fromhex(SECRET), b"user_x=1&vpc_A=x y&vpc_B=2", hashlib.sha256)
        .hexdigest()
        .upper()
    )
    assert onepay.sign(params, SECRET) == expected
    assert onepay.verify({**params, "vpc_SecureHash": expected.lower()}, SECRET)
    assert not onepay.verify({**params, "vpc_B": "3", "vpc_SecureHash": expected}, SECRET)
    assert not onepay.verify(params, SECRET)


def test_live_mode_needs_credentials(settings):
    settings.ONEPAY_MODE = "live"
    with pytest.raises(onepay.OnePayConfigError):
        onepay.OnePayConfig.from_settings()
    settings.ONEPAY_MERCHANT, settings.ONEPAY_ACCESS_CODE = "M", "A"
    settings.ONEPAY_SECURE_SECRET = "not-hex"
    with pytest.raises(onepay.OnePayConfigError):
        onepay.OnePayConfig.from_settings()
    settings.ONEPAY_SECURE_SECRET = "AB12"
    cfg = onepay.OnePayConfig.from_settings()
    assert cfg.payment_url == onepay.LIVE_PAYMENT_URL and not cfg.sandbox


# --- Catalog -----------------------------------------------------------------------------


def test_plans_have_vnd_prices(settings):
    data = APIClient().get("/api/auth/plans/").json()
    prices = {p["code"]: (p["price_vnd"], p["price_label"]) for p in data["plans"]}
    assert prices == {
        "basic": (0, "Miễn phí"),
        "pro": (499000, "499.000đ/tháng"),
        "enterprise": (1199000, "1.199.000đ/tháng"),
    }
    # The public page must not promise card payment while the gateway is only the sandbox.
    assert data["online_payment"] is False
    settings.ONEPAY_MODE = "live"
    assert APIClient().get("/api/auth/plans/").json()["online_payment"] is True


# --- Checkout ----------------------------------------------------------------------------


def test_checkout_builds_signed_onepay_url(client_a, tenant_a):
    resp = checkout(client_a, "enterprise", 3)
    assert resp.status_code == 201, resp.content
    order = PaymentOrder.objects.get(tenant=tenant_a)
    assert order.amount_vnd == 1199000 * 3 and order.status == "pending"
    assert order.sandbox and order.data_origin == "demo"
    url = urlparse(resp.json()["redirect_url"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == onepay.SANDBOX_PAYMENT_URL
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert q["vpc_Amount"] == str(1199000 * 3 * 100)
    assert q["vpc_MerchTxnRef"] == order.order_code
    assert q["vpc_ReturnURL"] == "https://app.test/api/billing/onepay/return/"
    assert q["vpc_Currency"] == "VND" and q["vpc_Command"] == "pay"
    assert len(q["vpc_OrderInfo"]) <= 34
    assert onepay.verify(q, SECRET)
    assert AuditLog.objects.filter(tenant=tenant_a, action="billing.checkout_created").exists()


def test_checkout_rules(client_a, tenant_a, admin_a, settings):
    assert checkout(auth_client(admin_a)).status_code == 403  # owner only
    assert checkout(client_a, "basic").status_code == 400
    assert checkout(client_a, "pro", 5).status_code == 400  # not a month option
    settings.BILLING_SANDBOX_TENANTS = []
    resp = checkout(client_a)
    assert resp.status_code == 400 and "chạy thử" in resp.json()["detail"]
    settings.BILLING_SANDBOX_TENANTS = [tenant_a.slug]
    settings.BILLING_ENABLED = False
    assert checkout(client_a).status_code == 400
    assert not PaymentOrder.objects.exists()


def test_cannot_buy_lower_tier_than_manual_tier(client_a, tenant_a):
    tenant_a.subscription_tier = "enterprise"
    tenant_a.save()
    resp = checkout(client_a, "pro")
    assert resp.status_code == 400 and "cao hơn" in resp.json()["detail"]


def test_status_endpoint(client_a, settings, tenant_a):
    data = client_a.get("/api/billing/status/").json()
    assert data["online_payment"] is True and data["sandbox"] is True
    assert data["month_options"] == [1, 3, 6, 12]
    assert data["ai_turns"] == {
        "used": 0,
        "limit": 200,
        "remaining": 200,
        "over": False,
        "period_start": data["ai_turns"]["period_start"],
        "tier_name": "Base",
    }
    settings.BILLING_SANDBOX_TENANTS = []
    assert client_a.get("/api/billing/status/").json()["online_payment"] is False


# --- Settlement --------------------------------------------------------------------------


def _order(client, tier="pro", months=1):
    assert checkout(client, tier, months).status_code == 201
    return PaymentOrder.objects.latest("id")


def test_return_success_activates_plan(
    client_a, tenant_a, owner_a, django_capture_on_commit_callbacks
):
    order = _order(client_a)
    with django_capture_on_commit_callbacks(execute=True):
        resp = APIClient().get("/api/billing/onepay/return/", onepay_reply(order))
    assert resp.status_code == 302
    assert resp["Location"] == f"https://app.test/app/#/billing/result/{order.order_code}"
    order.refresh_from_db()
    tenant_a.refresh_from_db()
    assert order.status == "paid" and order.confirmed_via == "return"
    assert order.provider_txn_no == "1234567"
    assert tenant_a.subscription_tier == "pro"
    info = tenant_a.settings["billing"]
    assert info["auto_expire"] and info["plan"] == "pro" and info["last_order"] == order.order_code
    assert order.period_end - order.period_start == timedelta(days=30)
    actions = set(AuditLog.objects.filter(tenant=tenant_a).values_list("action", flat=True))
    assert {"billing.order_paid", "tenant.plan_activated"} <= actions
    subjects = [m.subject for m in mail.outbox]
    assert any("Thanh toán thành công" in s for s in subjects)
    assert any("Đã thu tiền" in s for s in subjects)
    # The owner sees it in history
    hist = client_a.get("/api/billing/orders/").json()["results"]
    assert hist[0]["order_code"] == order.order_code and hist[0]["status"] == "paid"


def test_ipn_is_idempotent_with_return(client_a, tenant_a):
    order = _order(client_a)
    params = onepay_reply(order)
    r1 = APIClient().get("/api/billing/onepay/ipn/", params)
    assert r1.content.decode() == onepay.IPN_OK
    r2 = APIClient().get("/api/billing/onepay/return/", params)
    assert r2.status_code == 302
    r3 = APIClient().post("/api/billing/onepay/ipn/", params)
    assert r3.content.decode() == onepay.IPN_OK
    order.refresh_from_db()
    assert order.confirmed_via == "ipn"
    assert AuditLog.objects.filter(action="tenant.plan_activated").count() == 1
    tenant_a.refresh_from_db()
    end = services.paid_until(tenant_a)
    assert end - order.paid_at < timedelta(days=30, minutes=1)


def test_bad_signature_changes_nothing(client_a, tenant_a):
    order = _order(client_a)
    params = onepay_reply(order)
    params["vpc_Amount"] = "100"  # tampered after signing
    assert APIClient().get("/api/billing/onepay/ipn/", params).content.decode() == onepay.IPN_BAD
    resp = APIClient().get("/api/billing/onepay/return/", params)
    assert resp["Location"].endswith("/billing/result/invalid")
    order.refresh_from_db()
    tenant_a.refresh_from_db()
    assert order.status == "pending" and tenant_a.subscription_tier == "basic"


def test_amount_mismatch_with_valid_signature_is_not_activated(
    client_a, tenant_a, django_capture_on_commit_callbacks
):
    order = _order(client_a)
    with django_capture_on_commit_callbacks(execute=True):
        APIClient().get("/api/billing/onepay/ipn/", onepay_reply(order, vpc_Amount="100"))
    order.refresh_from_db()
    tenant_a.refresh_from_db()
    assert order.status == "failed" and tenant_a.subscription_tier == "basic"
    assert any("CẦN KIỂM TRA" in m.subject for m in mail.outbox)


def test_declined_payment(client_a, tenant_a):
    order = _order(client_a)
    APIClient().get("/api/billing/onepay/return/", onepay_reply(order, code="99"))
    order.refresh_from_db()
    assert order.status == "failed" and order.response_message == "Bạn đã hủy giao dịch."
    # A later success for the same order (e.g. delayed IPN) still settles it
    APIClient().get("/api/billing/onepay/ipn/", onepay_reply(order, code="0"))
    order.refresh_from_db()
    assert order.status == "paid"


def test_unknown_order_acknowledged(client_a):
    order = _order(client_a)
    params = onepay_reply(order, vpc_MerchTxnRef="ZAUNKNOWN")
    assert APIClient().get("/api/billing/onepay/ipn/", params).content.decode() == onepay.IPN_OK


def test_renewal_extends_period(client_a, tenant_a):
    first = _order(client_a)
    APIClient().get("/api/billing/onepay/ipn/", onepay_reply(first))
    tenant_a.refresh_from_db()
    end1 = services.paid_until(tenant_a)
    second = _order(client_a, "pro", 3)
    APIClient().get("/api/billing/onepay/ipn/", onepay_reply(second))
    tenant_a.refresh_from_db()
    assert services.paid_until(tenant_a) == end1 + timedelta(days=90)


# --- Tenant isolation --------------------------------------------------------------------


def test_orders_are_tenant_scoped(client_a, client_b):
    order = _order(client_a)
    assert client_b.get("/api/billing/orders/").json()["results"] == []
    assert client_b.get(f"/api/billing/orders/{order.order_code}/").status_code == 404
    assert client_a.get(f"/api/billing/orders/{order.order_code}/").status_code == 200


def test_owner_cannot_forge_billing_settings(client_a, tenant_a):
    resp = client_a.patch(
        "/api/tenant/",
        {"settings": {"billing": {"paid_until": "2099-01-01"}, "limits": {"max_channels": 999}}},
        format="json",
    )
    assert resp.status_code == 200
    tenant_a.refresh_from_db()
    assert "billing" not in tenant_a.settings and "limits" not in tenant_a.settings


# --- Housekeeping ------------------------------------------------------------------------


def test_expiry_reminder_then_downgrade(client_a, tenant_a, settings):
    order = _order(client_a)
    APIClient().get("/api/billing/onepay/ipn/", onepay_reply(order))
    tenant_a.refresh_from_db()
    end = services.paid_until(tenant_a)
    mail.outbox.clear()
    assert services.expire_paid_plans(now=end - timedelta(days=10)) == {"reminded": 0, "expired": 0}
    assert services.expire_paid_plans(now=end - timedelta(days=2)) == {"reminded": 1, "expired": 0}
    assert services.expire_paid_plans(now=end - timedelta(days=1)) == {"reminded": 0, "expired": 0}
    assert services.expire_paid_plans(now=end + timedelta(days=1)) == {"reminded": 0, "expired": 0}
    assert services.expire_paid_plans(now=end + timedelta(days=4)) == {"reminded": 0, "expired": 1}
    tenant_a.refresh_from_db()
    assert tenant_a.subscription_tier == "basic"
    assert AuditLog.objects.filter(tenant=tenant_a, action="tenant.plan_expired").exists()
    assert len(mail.outbox) == 2


def test_expiry_never_touches_manual_tier(tenant_a):
    tenant_a.subscription_tier = "enterprise"
    tenant_a.settings = {
        "billing": {"plan": "pro", "auto_expire": True, "paid_until": "2020-01-01T00:00:00+00:00"}
    }
    tenant_a.save()
    assert services.expire_paid_plans()["expired"] == 0
    tenant_a.refresh_from_db()
    assert tenant_a.subscription_tier == "enterprise"


def test_stale_orders_expire(client_a):
    from apps.billing.tasks import billing_housekeeping

    order = _order(client_a)
    PaymentOrder.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(hours=2))
    assert billing_housekeeping()["expired_orders"] == 1
    order.refresh_from_db()
    assert order.status == "expired"
