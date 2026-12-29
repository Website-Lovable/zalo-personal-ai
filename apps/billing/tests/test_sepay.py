import hashlib
import hmac
import json
import time

import pytest
from django.core import mail

from apps.billing import sepay, services
from apps.billing.models import PaymentOrder
from common.models import AuditLog, DataOrigin
from conftest import auth_client

pytestmark = pytest.mark.django_db

SECRET = "sepay-webhook-secret-for-tests"  # noqa: S105 - test-only value


@pytest.fixture(autouse=True)
def _sepay_on(settings, tenant_a, owner_a):
    owner_a.email = "owner@a.test"
    owner_a.save()
    settings.BILLING_ENABLED = True
    settings.ONEPAY_MODE = "sandbox"
    settings.SEPAY_ENABLED = True
    settings.SEPAY_BANK_NAME = "ACB"
    settings.SEPAY_BANK_ACCOUNT = "123456789"
    settings.SEPAY_BANK_HOLDER = "NGUYEN THE SON"
    settings.SEPAY_WEBHOOK_SECRET = SECRET
    settings.SIGNUP_NOTIFY_EMAILS = ["ops@example.com"]
    settings.PUBLIC_BASE_URL = "https://app.test"


def checkout(client, tier="pro", months=1):
    return client.post(
        "/api/billing/checkout/",
        {"tier": tier, "months": months, "provider": "sepay"},
        format="json",
    )


def signed_headers(body: bytes, secret: str, timestamp: str | None = None):
    timestamp = timestamp or str(int(time.time()))
    sig = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return {
        "HTTP_X_SEPAY_SIGNATURE": f"sha256={sig}",
        "HTTP_X_SEPAY_TIMESTAMP": timestamp,
    }


def post_webhook(client, payload: dict, *, secret: str = SECRET, timestamp: str | None = None):
    body = json.dumps(payload).encode()
    headers = signed_headers(body, secret, timestamp)
    return client.post(
        "/api/billing/sepay/webhook/", data=body, content_type="application/json", **headers
    )


# --- Signature -----------------------------------------------------------------------------


def test_verify_signature_accepts_valid():
    body = b'{"id": 1}'
    ts = str(int(time.time()))
    sig = hmac.new(SECRET.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert sepay.verify_signature(body, ts, f"sha256={sig}", SECRET)
    assert sepay.verify_signature(body, ts, sig, SECRET)  # bare hex also accepted


def test_verify_signature_rejects_wrong_secret():
    body = b'{"id": 1}'
    ts = str(int(time.time()))
    sig = hmac.new(b"other-secret", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert not sepay.verify_signature(body, ts, f"sha256={sig}", SECRET)


def test_verify_signature_rejects_stale_timestamp():
    body = b'{"id": 1}'
    ts = str(int(time.time()) - 301)
    sig = hmac.new(SECRET.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert not sepay.verify_signature(body, ts, f"sha256={sig}", SECRET)


def test_verify_signature_rejects_missing_fields():
    assert not sepay.verify_signature(b"{}", "", "sha256=abc", SECRET)
    assert not sepay.verify_signature(b"{}", "123", "", SECRET)


# --- Order code extraction -----------------------------------------------------------------


def test_extract_order_code_finds_token_in_bank_memo():
    code = "ZA2612280830AB12CD"
    assert sepay.extract_order_code(f"CT tu 0123456 {code} chuyen khoan") == code
    assert sepay.extract_order_code("", f"  {code}") == code
    assert sepay.extract_order_code("khong co ma gi ca") is None


# --- Checkout --------------------------------------------------------------------------


def test_checkout_returns_bank_transfer_instructions(tenant_a, owner_a):
    client = auth_client(owner_a)
    r = checkout(client)
    assert r.status_code == 201, r.data
    bank = r.data["bank_transfer"]
    assert bank["bank_name"] == "ACB"
    assert bank["account_number"] == "123456789"
    assert bank["content"] == r.data["order"]["order_code"]
    assert r.data["redirect_url"] is None
    order = PaymentOrder.objects.get(order_code=r.data["order"]["order_code"])
    assert order.provider == PaymentOrder.Provider.SEPAY
    assert order.sandbox is False
    assert order.data_origin == DataOrigin.REAL


def test_checkout_blocked_when_sepay_disabled(settings, tenant_a, owner_a):
    settings.SEPAY_ENABLED = False
    client = auth_client(owner_a)
    r = checkout(client)
    assert r.status_code == 400


# --- Webhook settlement ------------------------------------------------------------------


def _order(tenant_a, owner_a, amount=499000):
    order, _bank = services.create_sepay_checkout(
        tenant=tenant_a, user=owner_a, tier="pro", months=1, client_ip="1.2.3.4"
    )
    order.amount_vnd = amount
    order.save(update_fields=["amount_vnd"])
    return order


def test_webhook_activates_plan_on_matching_amount(
    tenant_a, owner_a, django_capture_on_commit_callbacks
):
    order = _order(tenant_a, owner_a)
    payload = {
        "id": 555,
        "transferAmount": order.amount_vnd,
        "transferType": "in",
        "content": f"CT den {order.order_code} chuyen tien",
        "description": "",
        "accountNumber": "123456789",
    }
    with django_capture_on_commit_callbacks(execute=True):
        r = post_webhook(auth_client(owner_a), payload)
    assert r.status_code == 200
    assert r.data == {"success": True}
    order.refresh_from_db()
    assert order.status == PaymentOrder.Status.PAID
    assert order.sepay_txn_id == "555"
    assert order.confirmed_via == "sepay_wh"
    tenant_a.refresh_from_db()
    assert tenant_a.subscription_tier == "pro"
    assert AuditLog.objects.filter(action="tenant.plan_activated", tenant=tenant_a).exists()
    assert any("Thanh toán thành công" in m.subject for m in mail.outbox)


def test_webhook_rejects_bad_signature(tenant_a, owner_a):
    order = _order(tenant_a, owner_a)
    payload = {
        "id": 1,
        "transferAmount": order.amount_vnd,
        "transferType": "in",
        "content": order.order_code,
    }
    r = post_webhook(auth_client(owner_a), payload, secret="wrong-secret")
    assert r.status_code == 401
    order.refresh_from_db()
    assert order.status == PaymentOrder.Status.PENDING


def test_webhook_amount_mismatch_does_not_activate(
    tenant_a, owner_a, django_capture_on_commit_callbacks
):
    order = _order(tenant_a, owner_a)
    payload = {
        "id": 2,
        "transferAmount": order.amount_vnd - 1000,
        "transferType": "in",
        "content": order.order_code,
    }
    with django_capture_on_commit_callbacks(execute=True):
        r = post_webhook(auth_client(owner_a), payload)
    assert r.status_code == 200
    order.refresh_from_db()
    assert order.status == PaymentOrder.Status.FAILED
    tenant_a.refresh_from_db()
    assert tenant_a.subscription_tier != "pro"
    assert any("CẦN KIỂM TRA" in m.subject for m in mail.outbox)


def test_webhook_duplicate_delivery_is_idempotent(
    tenant_a, owner_a, django_capture_on_commit_callbacks
):
    order = _order(tenant_a, owner_a)
    payload = {
        "id": 777,
        "transferAmount": order.amount_vnd,
        "transferType": "in",
        "content": order.order_code,
    }
    with django_capture_on_commit_callbacks(execute=True):
        r1 = post_webhook(auth_client(owner_a), payload)
    with django_capture_on_commit_callbacks(execute=True):
        r2 = post_webhook(auth_client(owner_a), payload)
    assert r1.status_code == 200 and r2.status_code == 200
    order.refresh_from_db()
    assert order.status == PaymentOrder.Status.PAID
    assert len(mail.outbox) == 2  # only the first delivery notifies (paid + ops)


def test_webhook_ignores_unknown_order_code(tenant_a, owner_a):
    payload = {
        "id": 3,
        "transferAmount": 100000,
        "transferType": "in",
        "content": "ZA0000000000ZZZZZZ",
    }
    r = post_webhook(auth_client(owner_a), payload)
    assert r.status_code == 200
    assert r.data == {"success": True}


def test_webhook_ignores_outgoing_transfer(tenant_a, owner_a):
    order = _order(tenant_a, owner_a)
    payload = {
        "id": 4,
        "transferAmount": order.amount_vnd,
        "transferType": "out",
        "content": order.order_code,
    }
    r = post_webhook(auth_client(owner_a), payload)
    assert r.status_code == 200
    order.refresh_from_db()
    assert order.status == PaymentOrder.Status.PENDING


def test_webhook_503_when_misconfigured(settings, tenant_a, owner_a):
    settings.SEPAY_WEBHOOK_SECRET = ""
    r = post_webhook(auth_client(owner_a), {"id": 1}, secret="")
    assert r.status_code == 503


# --- Buying a plan without anyone being contacted (29/12) -----------------------------------


def test_public_price_list_promises_sepay_payment(client, settings):
    """The public price list must say a visitor can pay now, even while OnePay is sandboxed."""
    settings.ONEPAY_MODE = "sandbox"
    body = client.get("/api/auth/plans/").json()
    assert body["online_payment"] is False  # OnePay is not live
    assert body["sepay_payment"] is True


def test_public_price_list_without_sepay(client, settings):
    settings.SEPAY_ENABLED = False
    body = client.get("/api/auth/plans/").json()
    assert body["sepay_payment"] is False


def test_checkout_twice_reuses_the_pending_order(owner_a):
    """Opening the same checkout again shows the same QR instead of minting a second order."""
    client = auth_client(owner_a)
    first = checkout(client)
    second = checkout(client)
    assert first.status_code == second.status_code == 201
    assert first.data["order"]["order_code"] == second.data["order"]["order_code"]
    assert first.data["bank_transfer"]["qr_url"] == second.data["bank_transfer"]["qr_url"]
    assert PaymentOrder.objects.filter(provider=PaymentOrder.Provider.SEPAY).count() == 1


def test_checkout_for_another_amount_makes_its_own_order(owner_a):
    client = auth_client(owner_a)
    one_month = checkout(client, months=1)
    three_months = checkout(client, months=3)
    assert one_month.data["order"]["order_code"] != three_months.data["order"]["order_code"]
    assert PaymentOrder.objects.filter(provider=PaymentOrder.Provider.SEPAY).count() == 2


def test_a_paid_order_is_not_reused(owner_a):
    """Renewing after a paid order must start a new order, not hand back the paid one."""
    client = auth_client(owner_a)
    paid = checkout(client)
    order = PaymentOrder.objects.get(order_code=paid.data["order"]["order_code"])
    order.status = PaymentOrder.Status.PAID
    order.save(update_fields=["status"])
    again = checkout(client)
    assert again.data["order"]["order_code"] != order.order_code


def test_privacy_page_names_sepay_not_only_onepay(client):
    page = client.get("/bao-mat/").content.decode()
    assert "SePay" in page
    assert "không lưu thông tin đăng nhập ngân hàng" in page
    assert "bản dự thảo" not in page  # approved 29/12/2026
