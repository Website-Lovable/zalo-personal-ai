"""Free trial: try Pro first, nothing charged, back to Base at the end, once per tenant."""

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.billing import onepay, services, trial
from apps.billing.models import PaymentOrder
from common.models import AuditLog
from conftest import auth_client
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db

URL = "/api/billing/trial/"


@pytest.fixture(autouse=True)
def _trial_on(settings, owner_a):
    settings.SIGNUP_TRIAL_DAYS = 14
    settings.SIGNUP_TRIAL_TIER = "pro"
    settings.PUBLIC_BASE_URL = "https://app.test"
    owner_a.email = "owner@a.test"
    owner_a.save()


def _status(client):
    return client.get("/api/billing/status/").json()


def test_owner_starts_the_trial_once(client_a, tenant_a, tenant_b):
    offer = _status(client_a)["trial"]
    assert offer["available"] is True and offer["active"] is False and offer["days"] == 14
    assert client_a.post(URL).status_code == 200

    tenant_a.refresh_from_db()
    tenant_b.refresh_from_db()
    assert tenant_a.subscription_tier == "pro"
    assert tenant_b.subscription_tier == "basic"  # never another customer
    now = _status(client_a)
    assert now["trial"]["active"] is True and now["trial"]["days_left"] == 14
    assert now["paid_until"] is None  # a trial is not a paid period
    assert client_a.get("/api/dashboard/analytics/export/").status_code == 200

    assert client_a.post(URL).status_code == 400
    services.expire_paid_plans(now=timezone.now() + timedelta(days=15))
    assert client_a.post(URL).status_code == 400
    assert PaymentOrder.objects.count() == 0


def test_only_the_owner_starts_it(admin_a, viewer_a):
    for user in (admin_a, viewer_a):
        assert auth_client(user).post(URL).status_code == 403
    assert APIClient().post(URL).status_code == 401


def test_trial_ends_on_time_without_grace_and_keeps_data(client_a, tenant_a):
    client_a.post(URL)
    start = timezone.now()
    assert services.expire_paid_plans(now=start + timedelta(days=10)) == {
        "reminded": 0,
        "expired": 0,
    }
    mail.outbox.clear()
    assert services.expire_paid_plans(now=start + timedelta(days=12))["reminded"] == 1
    assert "dùng thử" in mail.outbox[0].subject and "không trừ tiền" in mail.outbox[0].body
    assert services.expire_paid_plans(now=start + timedelta(days=12))["reminded"] == 0

    assert services.expire_paid_plans(now=start + timedelta(days=14, hours=1))["expired"] == 1
    assert "không bị trừ tiền" in mail.outbox[-1].body
    assert "https://app.test/app/#/plan" in mail.outbox[-1].body
    tenant_a.refresh_from_db()
    assert tenant_a.subscription_tier == "basic" and User.objects.filter(tenant=tenant_a).exists()
    assert trial.state(tenant_a)["active"] is False
    assert AuditLog.objects.filter(action="tenant.trial_ended").count() == 1


def test_new_signup_starts_on_the_trial(settings):
    settings.SIGNUP_EMAIL_VERIFICATION = False
    r = APIClient().post(
        "/api/auth/register/",
        {
            "tenant_name": "Hoa Mai",
            "username": "hoamai",
            "email": "hoamai@example.com",
            "password": "Mat-khau-tot-99",
            "phone": "0901234567",
            "accept_terms": True,
        },
        format="json",
    )
    assert r.status_code == 201
    tenant = User.objects.get(username="hoamai").tenant
    assert tenant.subscription_tier == "pro" and trial.is_active(tenant)


def test_trial_starts_when_the_email_is_confirmed(settings, django_capture_on_commit_callbacks):
    settings.SIGNUP_EMAIL_VERIFICATION = True
    body = {
        "tenant_name": "Hoa Mai",
        "username": "hoamai",
        "email": "hoamai@example.com",
        "password": "Mat-khau-tot-99",
        "phone": "0901234567",
        "accept_terms": True,
    }
    with django_capture_on_commit_callbacks(execute=True):
        APIClient().post("/api/auth/register/", body, format="json")
    user = User.objects.get(username="hoamai")
    assert user.tenant.subscription_tier == "basic"
    from apps.accounts.signup import make_verify_token

    token = {"token": make_verify_token(user)}
    assert APIClient().post("/api/auth/register/verify/", token).status_code == 200
    user.tenant.refresh_from_db()
    assert trial.is_active(user.tenant)


def test_buying_during_the_trial_keeps_the_remaining_days(client_a, tenant_a, settings):
    settings.BILLING_ENABLED = True
    settings.ONEPAY_MODE = "sandbox"
    settings.ONEPAY_MERCHANT = settings.ONEPAY_ACCESS_CODE = settings.ONEPAY_SECURE_SECRET = ""
    settings.BILLING_SANDBOX_TENANTS = [tenant_a.slug]
    client_a.post(URL)
    r = client_a.post("/api/billing/checkout/", {"tier": "pro", "months": 1}, format="json")
    assert r.status_code == 201, r.json()
    order = PaymentOrder.objects.get()
    reply = {
        "vpc_MerchTxnRef": order.order_code,
        "vpc_Merchant": onepay.SANDBOX_MERCHANT,
        "vpc_Amount": str(order.amount_vnd * 100),
        "vpc_TxnResponseCode": "0",
    }
    reply["vpc_SecureHash"] = onepay.sign(reply, onepay.SANDBOX_SECURE_SECRET)
    assert "confirm-success" in APIClient().get("/api/billing/onepay/ipn/", reply).content.decode()
    tenant_a.refresh_from_db()
    left = services.paid_until(tenant_a) - timezone.now()
    assert timedelta(days=43) < left <= timedelta(days=44)
    assert trial.is_active(tenant_a) is False
    # A paying customer gets the grace days again.
    after = services.paid_until(tenant_a) + timedelta(days=1)
    assert services.expire_paid_plans(now=after)["expired"] == 0


def test_operator_confirming_the_plan_ends_the_trial(client_a, tenant_a, tenant_b):
    """Customer paid by bank transfer during the Pro trial: the plan must not run out."""
    client_a.post(URL)
    boss = auth_client(UserFactory(tenant=tenant_b, role="owner", is_staff=True))
    row = [
        r for r in boss.get("/api/operator/tenants/").json()["results"] if r["id"] == tenant_a.pk
    ]
    assert row[0]["trial"]["active"] is True
    r = boss.patch(f"/api/operator/tenants/{tenant_a.pk}/", {"tier": "pro"}, format="json")
    assert r.status_code == 200
    services.expire_paid_plans(now=timezone.now() + timedelta(days=60))
    tenant_a.refresh_from_db()
    assert tenant_a.subscription_tier == "pro" and trial.is_active(tenant_a) is False


def test_no_trial_when_switched_off(client_a, settings):
    settings.SIGNUP_TRIAL_DAYS = 0
    assert _status(client_a)["trial"]["available"] is False
    assert client_a.post(URL).status_code == 400


def test_owner_cannot_give_itself_a_trial_through_settings(client_a, tenant_a):
    client_a.post(URL)
    services.expire_paid_plans(now=timezone.now() + timedelta(days=15))
    client_a.patch("/api/tenant/", {"settings": {"billing": {}}}, format="json")
    assert client_a.post(URL).status_code == 400
