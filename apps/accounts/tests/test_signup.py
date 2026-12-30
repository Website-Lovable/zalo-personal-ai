import re

import pytest
from django.core import mail
from rest_framework.test import APIClient

from apps.accounts.models import Tenant, User
from common.models import AuditLog
from conftest import auth_client
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db

REGISTER_URL = "/api/auth/register/"
VERIFY_URL = "/api/auth/register/verify/"
RESEND_URL = "/api/auth/register/resend/"
PASSWORD = "Dang-ky-2026!"
LINK_RE = re.compile(r"/app/#/verify-email/([A-Za-z0-9_:\-]+)")


@pytest.fixture(autouse=True)
def _verification_on(settings):
    settings.SELF_SIGNUP_ENABLED = True
    settings.SIGNUP_EMAIL_VERIFICATION = True
    settings.SIGNUP_NOTIFY_EMAILS = ["ops@example.com"]


def _payload(**overrides):
    data = {
        "tenant_name": "Cửa hàng Hoa Mai",
        "full_name": "Nguyễn Hoa Mai",
        "username": "hoamai",
        "email": "HoaMai@Example.com",
        "phone": "0901 234 567",
        "password": PASSWORD,
        "plan": "basic",
        "accept_terms": True,
    }
    data.update(overrides)
    return data


def _register(capture, **overrides):
    with capture(execute=True):
        return APIClient().post(REGISTER_URL, _payload(**overrides), format="json")


def _token_from_mail(to="hoamai@example.com"):
    msgs = [m for m in mail.outbox if to in m.to]
    assert msgs, [m.to for m in mail.outbox]
    match = LINK_RE.search(msgs[-1].body)
    assert match, msgs[-1].body
    return match.group(1)


def _login(username="hoamai", password=PASSWORD):
    return APIClient().post(
        "/api/auth/login/", {"username": username, "password": password}, format="json"
    )


# --- Plans catalog -------------------------------------------------------------------------


def test_plans_catalog_is_public(settings):
    body = APIClient().get("/api/auth/plans/").json()
    assert body["signup_enabled"] is True and body["online_payment"] is False
    plans = {p["code"]: p for p in body["plans"]}
    assert [p["code"] for p in body["plans"]] == ["basic", "pro", "enterprise"]
    assert plans["basic"]["name"] == "Base" and plans["basic"]["price_usd"] == 0
    assert plans["pro"]["price_usd"] == 20 and plans["enterprise"]["price_usd"] == 50
    assert plans["basic"]["limits"]["max_channels"] == 2
    assert plans["pro"]["limits"]["max_channels"] > plans["basic"]["limits"]["max_channels"]
    settings.SELF_SIGNUP_ENABLED = False
    assert APIClient().get("/api/auth/plans/").json()["signup_enabled"] is False


# --- Register + verify ---------------------------------------------------------------------


def test_register_creates_inactive_owner_on_base_and_sends_link(
    django_capture_on_commit_callbacks,
):
    response = _register(django_capture_on_commit_callbacks)
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["verification_required"] is True
    assert "access" not in body and "refresh" not in body
    user = User.objects.get(username="hoamai")
    assert not user.is_active and user.role == "owner"
    assert user.email == "hoamai@example.com" and user.phone == "0901 234 567"
    assert (user.first_name, user.last_name) == ("Nguyễn", "Hoa Mai")
    tenant = user.tenant
    assert tenant.subscription_tier == "basic"
    signup = tenant.settings["signup"]
    assert signup["source"] == "self_signup" and signup["email_verified_at"] is None
    assert signup["requested_tier"] is None and signup["accepted_terms_at"]
    assert _token_from_mail()
    assert any("ops@example.com" in m.to for m in mail.outbox)
    assert AuditLog.objects.filter(action="auth.signup_verify_sent", tenant=tenant).exists()


def test_paid_plan_at_signup_starts_on_base_and_records_request(
    django_capture_on_commit_callbacks,
):
    assert _register(django_capture_on_commit_callbacks, plan="pro").status_code == 201
    tenant = Tenant.objects.get(users__username="hoamai")
    assert tenant.subscription_tier == "basic"
    assert tenant.settings["signup"]["requested_tier"] == "pro"
    assert AuditLog.objects.filter(action="tenant.upgrade_requested", tenant=tenant).exists()
    ops = [m for m in mail.outbox if "ops@example.com" in m.to]
    assert any("nâng cấp gói Pro" in m.subject for m in ops)


def test_verify_hands_back_the_plan_picked_at_signup(django_capture_on_commit_callbacks):
    """The plan chosen on the form must survive the e-mail link, so the app can open "Gói và
    thanh toán" on it instead of dropping the buyer on the dashboard (bug 29/12)."""
    _register(django_capture_on_commit_callbacks, plan="pro")
    body = APIClient().post(VERIFY_URL, {"token": _token_from_mail()}, format="json").json()
    assert body["requested_tier"] == "pro"
    assert body["requested_tier_name"] == "Pro"


def test_verify_on_the_free_plan_asks_for_nothing(django_capture_on_commit_callbacks):
    _register(django_capture_on_commit_callbacks, plan="basic")
    body = APIClient().post(VERIFY_URL, {"token": _token_from_mail()}, format="json").json()
    assert body["requested_tier"] is None


def test_login_before_verification_explains_why(django_capture_on_commit_callbacks):
    _register(django_capture_on_commit_callbacks)
    response = _login()
    assert response.status_code == 403
    assert response.json()["code"] == "email_not_verified"
    # A wrong password still gets the normal answer: no hint the account exists.
    assert _login(password="wrong-pass-123").status_code == 401


def test_verify_link_activates_and_logs_in_once(django_capture_on_commit_callbacks):
    _register(django_capture_on_commit_callbacks)
    token = _token_from_mail()
    response = APIClient().post(VERIFY_URL, {"token": token}, format="json")
    assert response.status_code == 200, response.content
    access = response.json()["access"]
    user = User.objects.get(username="hoamai")
    assert user.is_active and user.tenant.settings["signup"]["email_verified_at"]
    me = APIClient()
    me.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    assert me.get("/api/auth/me/").json()["username"] == "hoamai"
    assert _login().status_code == 200
    # Second click: already active.
    assert APIClient().post(VERIFY_URL, {"token": token}, format="json").status_code == 409
    assert AuditLog.objects.filter(action="auth.signup_verified", user=user).count() == 1


def test_old_link_never_reactivates_a_disabled_owner(django_capture_on_commit_callbacks):
    _register(django_capture_on_commit_callbacks)
    token = _token_from_mail()
    assert APIClient().post(VERIFY_URL, {"token": token}, format="json").status_code == 200
    User.objects.filter(username="hoamai").update(is_active=False)
    assert APIClient().post(VERIFY_URL, {"token": token}, format="json").status_code == 400
    assert not User.objects.get(username="hoamai").is_active


def test_bad_or_expired_token_is_rejected(settings, django_capture_on_commit_callbacks):
    _register(django_capture_on_commit_callbacks)
    token = _token_from_mail()
    assert APIClient().post(VERIFY_URL, {"token": token + "x"}, format="json").status_code == 400
    settings.SIGNUP_VERIFY_TIMEOUT = -1
    assert APIClient().post(VERIFY_URL, {"token": token}, format="json").status_code == 400
    assert not User.objects.get(username="hoamai").is_active


def test_token_is_bound_to_the_email(django_capture_on_commit_callbacks):
    _register(django_capture_on_commit_callbacks)
    token = _token_from_mail()
    User.objects.filter(username="hoamai").update(email="other@example.com")
    assert APIClient().post(VERIFY_URL, {"token": token}, format="json").status_code == 400


@pytest.mark.parametrize(
    "override, field",
    [
        ({"accept_terms": False}, "accept_terms"),
        ({"email": ""}, "email"),
        ({"plan": "gold"}, "plan"),
        ({"username": "has space"}, "username"),
        ({"phone": "abc"}, "phone"),
    ],
)
def test_register_validation(override, field, django_capture_on_commit_callbacks):
    response = _register(django_capture_on_commit_callbacks, **override)
    assert response.status_code == 400
    assert field in response.json()
    assert not User.objects.filter(username="hoamai").exists()


def test_email_and_username_must_be_unique(tenant_a, django_capture_on_commit_callbacks):
    UserFactory(tenant=tenant_a, username="taken", email="taken@example.com")
    r = _register(django_capture_on_commit_callbacks, email="TAKEN@example.com")
    assert r.status_code == 400 and "email" in r.json()
    r = _register(django_capture_on_commit_callbacks, username="TAKEN")
    assert r.status_code == 400 and "username" in r.json()


def test_register_without_verification_returns_tokens(settings, django_capture_on_commit_callbacks):
    settings.SIGNUP_EMAIL_VERIFICATION = False
    body = _register(django_capture_on_commit_callbacks).json()
    assert body["verification_required"] is False and body["access"]
    assert User.objects.get(username="hoamai").is_active


# --- Resend --------------------------------------------------------------------------------


def test_resend_only_mails_pending_accounts(tenant_a, django_capture_on_commit_callbacks):
    _register(django_capture_on_commit_callbacks)
    UserFactory(tenant=tenant_a, email="active@example.com")
    mail.outbox.clear()
    for email in ("hoamai@example.com", "active@example.com", "nobody@example.com"):
        response = APIClient().post(RESEND_URL, {"email": email}, format="json")
        assert response.status_code == 200
    assert [m.to for m in mail.outbox] == [["hoamai@example.com"]]
    # The new link works.
    token = _token_from_mail()
    assert APIClient().post(VERIFY_URL, {"token": token}, format="json").status_code == 200


def test_resend_is_throttled_per_email(django_capture_on_commit_callbacks):
    _register(django_capture_on_commit_callbacks)
    codes = [
        APIClient()
        .post(RESEND_URL, {"email": "hoamai@example.com"}, format="json", REMOTE_ADDR=f"10.0.0.{i}")
        .status_code
        for i in range(4)
    ]
    assert codes == [200, 200, 200, 429]


# --- Upgrade requests ----------------------------------------------------------------------


def test_owner_can_request_upgrade(owner_a, tenant_b):
    client = auth_client(owner_a)
    response = client.post("/api/plan/upgrade-request/", {"tier": "enterprise"}, format="json")
    assert response.status_code == 200, response.content
    owner_a.tenant.refresh_from_db()
    assert owner_a.tenant.settings["signup"]["requested_tier"] == "enterprise"
    assert client.get("/api/plan/").json()["requested_tier"] == "enterprise"
    assert any("Enterprise" in m.subject for m in mail.outbox)
    log = AuditLog.objects.get(action="tenant.upgrade_requested")
    assert log.tenant == owner_a.tenant
    # Other tenants untouched.
    tenant_b.refresh_from_db()
    assert "signup" not in (tenant_b.settings or {})


def test_upgrade_request_rules(owner_a, admin_a):
    assert (
        auth_client(admin_a)
        .post("/api/plan/upgrade-request/", {"tier": "pro"}, format="json")
        .status_code
        == 403
    )
    client = auth_client(owner_a)
    assert (
        client.post("/api/plan/upgrade-request/", {"tier": "basic"}, format="json").status_code
        == 400
    )
    Tenant.objects.filter(pk=owner_a.tenant_id).update(subscription_tier="pro")
    assert (
        client.post("/api/plan/upgrade-request/", {"tier": "pro"}, format="json").status_code == 400
    )


# --- Operator switches the tier ------------------------------------------------------------


def test_operator_changes_tier_and_clears_request(owner_a):
    auth_client(owner_a).post("/api/plan/upgrade-request/", {"tier": "pro"}, format="json")
    url = f"/api/operator/tenants/{owner_a.tenant_id}/"
    assert auth_client(owner_a).patch(url, {"tier": "pro"}, format="json").status_code == 403
    operator = UserFactory(tenant=None, is_staff=True)
    client = auth_client(operator)
    rows = client.get("/api/operator/tenants/").json()["results"]
    assert [r["requested_tier"] for r in rows if r["id"] == owner_a.tenant_id] == ["pro"]
    assert client.patch(url, {"tier": "gold"}, format="json").status_code == 400
    assert (
        client.patch("/api/operator/tenants/999999/", {"tier": "pro"}, format="json").status_code
        == 404
    )
    response = client.patch(url, {"tier": "pro"}, format="json")
    assert response.status_code == 200
    owner_a.tenant.refresh_from_db()
    assert owner_a.tenant.subscription_tier == "pro"
    assert owner_a.tenant.settings["signup"]["requested_tier"] is None
    assert AuditLog.objects.filter(action="operator.tenant_tier_changed").exists()


def _register_from(ip, n):
    return APIClient().post(
        "/api/auth/register/",
        {
            "tenant_name": f"Cty {n}",
            "username": f"khach{n}",
            "email": f"khach{n}@cty.vn",
            "phone": f"09010000{n:02d}",
            "password": "S3cure-pass-123",
            "accept_terms": True,
        },
        format="json",
        REMOTE_ADDR=ip,
    )


@pytest.mark.parametrize("phone", [None, "", "12 34 56 7"])
def test_phone_is_required(phone, django_capture_on_commit_callbacks):
    body = _payload(phone=phone)
    if phone is None:
        del body["phone"]
    response = APIClient().post(REGISTER_URL, body, format="json")
    assert response.status_code == 400 and "phone" in response.data


def test_accounts_per_address_are_capped_for_a_day(settings, django_capture_on_commit_callbacks):
    settings.SIGNUP_MAX_PER_IP_PER_DAY = 2
    with django_capture_on_commit_callbacks(execute=True):
        assert [_register_from("8.8.8.8", n).status_code for n in range(3)] == [201, 201, 429]
        assert _register_from("1.1.1.1", 9).status_code == 201


def test_a_private_address_is_never_capped(settings, django_capture_on_commit_callbacks):
    """An unconfigured proxy shows every visitor as one private IP: do not shut signup."""
    settings.SIGNUP_MAX_PER_IP_PER_DAY = 1
    with django_capture_on_commit_callbacks(execute=True):
        assert [_register_from("172.18.0.5", n).status_code for n in range(3)] == [201] * 3


def test_accounts_per_hour_are_capped_across_addresses(
    settings, django_capture_on_commit_callbacks
):
    settings.SIGNUP_MAX_PER_HOUR = 2
    with django_capture_on_commit_callbacks(execute=True):
        codes = [_register_from(f"8.8.4.{n}", n).status_code for n in range(3)]
    assert codes == [201, 201, 429]
