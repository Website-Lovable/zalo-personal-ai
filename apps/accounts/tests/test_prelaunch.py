"""Regression tests for the account bugs found in the pre-launch test round (24/12/2026)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.db import connection, connections
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import StaffInvite, Tenant, User
from common.models import AuditLog
from conftest import auth_client
from tests.factories import TenantFactory, UserFactory

pytestmark = pytest.mark.django_db

PASSWORD = "Mat-khau-cu-77"
NEW = "Mat-khau-moi-88"


def _login(name, password=PASSWORD):
    return APIClient().post(
        "/api/auth/login/", {"username": name, "password": password}, format="json"
    )


@pytest.fixture
def lan(tenant_a):
    user = UserFactory(tenant=tenant_a, role="staff", username="Lan.Nguyen", email="lan@a.test")
    user.set_password(PASSWORD)
    user.save()
    return user


# --- Login -------------------------------------------------------------------------------


@pytest.mark.parametrize("typed", ["Lan.Nguyen", "lan.nguyen", " LAN.NGUYEN ", "Lan@A.test"])
def test_login_accepts_any_case_and_the_email(lan, typed):
    assert _login(typed).status_code == 200


def test_login_never_guesses_between_two_accounts(lan, tenant_b):
    twin = UserFactory(tenant=tenant_b, username="lan.NGUYEN", email="lan@a.test")
    twin.set_password(PASSWORD)
    twin.save()
    assert _login("lan@a.test").status_code == 401  # two owners of that e-mail
    assert _login("LAN.nguyen").status_code == 401  # two names that differ only in case
    assert _login("lan.NGUYEN").json()["tenant_id"] == tenant_b.pk  # exact name still works


# --- Own profile and password ------------------------------------------------------------


def test_anyone_edits_own_name_but_email_needs_the_password(lan):
    client = auth_client(lan)
    r = client.patch("/api/auth/me/", {"first_name": "Lan", "phone": "0901 234 567"}, format="json")
    assert r.status_code == 200 and r.json()["first_name"] == "Lan"
    r = client.patch("/api/auth/me/", {"email": "moi@a.test"}, format="json")
    assert r.status_code == 400 and "current_password" in r.json()
    r = client.patch(
        "/api/auth/me/", {"email": "Moi@A.test", "current_password": PASSWORD}, format="json"
    )
    assert r.status_code == 200 and r.json()["email"] == "moi@a.test"


def test_profile_cannot_raise_own_role_or_take_a_used_email(lan, owner_b):
    owner_b.email = "chu@b.test"
    owner_b.save()
    client = auth_client(lan)
    body = {"role": "owner", "is_staff": True, "tenant": owner_b.tenant_id, "username": "x"}
    assert client.patch("/api/auth/me/", body, format="json").status_code == 200
    lan.refresh_from_db()
    assert (lan.role, lan.is_staff, lan.username) == ("staff", False, "Lan.Nguyen")
    assert lan.tenant_id != owner_b.tenant_id
    r = client.patch(
        "/api/auth/me/", {"email": "CHU@b.test", "current_password": PASSWORD}, format="json"
    )
    assert r.status_code == 400 and "email" in r.json()


def test_change_password_logs_the_other_devices_out(lan):
    other_device = _login("Lan.Nguyen").json()["refresh"]
    client = auth_client(lan)
    url = "/api/auth/change-password/"
    wrong = client.post(url, {"current_password": "sai", "new_password": NEW}, format="json")
    assert wrong.status_code == 400 and "current_password" in wrong.json()
    weak = client.post(url, {"current_password": PASSWORD, "new_password": "12345678"})
    assert weak.status_code == 400 and "new_password" in weak.json()
    done = client.post(url, {"current_password": PASSWORD, "new_password": NEW}, format="json")
    assert done.status_code == 200

    refresh = "/api/auth/refresh-token/"
    assert APIClient().post(refresh, {"refresh": other_device}).status_code == 401
    assert APIClient().post(refresh, {"refresh": done.json()["refresh"]}).status_code == 200
    assert _login("Lan.Nguyen").status_code == 401
    assert _login("Lan.Nguyen", NEW).status_code == 200
    entry = AuditLog.objects.get(action="auth.password_changed")
    assert NEW not in str(entry.changes)


# --- The owner account --------------------------------------------------------------------


@pytest.mark.parametrize("change", [{"role": "viewer"}, {"is_active": False}])
def test_owner_cannot_leave_the_company_without_an_owner(client_a, owner_a, change):
    assert client_a.patch(f"/api/users/{owner_a.pk}/", change, format="json").status_code == 400
    owner_a.refresh_from_db()
    assert owner_a.role == "owner" and owner_a.is_active


def test_the_owner_role_is_never_handed_out(client_a, lan):
    r = client_a.patch(f"/api/users/{lan.pk}/", {"role": "owner"}, format="json")
    assert r.status_code == 400
    body = {"username": "chu2", "role": "owner", "password": PASSWORD}
    assert client_a.post("/api/users/", body, format="json").status_code == 400


def test_owner_cannot_open_paid_features_for_free(client_a, tenant_a):
    export = "/api/dashboard/analytics/export/"
    assert client_a.get(export).status_code == 403
    body = {"settings": {"features": {"analytics_export": True}, "limits": {"max_users": 999}}}
    assert client_a.patch("/api/tenant/", body, format="json").status_code == 200
    assert client_a.get(export).status_code == 403
    tenant_a.refresh_from_db()
    assert "features" not in tenant_a.settings and "limits" not in tenant_a.settings


# --- Invites -----------------------------------------------------------------------------


def _invite(tenant, **over):
    return StaffInvite.objects.create(
        **{"tenant": tenant, "role": "staff", "expires_at": timezone.now() + timedelta(days=1)}
        | over
    )


def _accept(invite, username):
    body = {"username": username, "password": PASSWORD}
    return APIClient().post(f"/api/auth/invite/{invite.token}/", body, format="json")


def test_invites_respect_the_plan_limit(client_a, owner_a, tenant_a):
    tenant_a.settings = {"limits": {"max_users": 2}}
    tenant_a.save()
    first = client_a.post("/api/invites/", {"role": "staff"}, format="json")
    assert first.status_code == 201
    full = client_a.post("/api/invites/", {"role": "staff"}, format="json")
    assert full.status_code == 400 and "người dùng" in str(full.json())

    late = _invite(tenant_a)  # sent before the plan got smaller
    assert _accept(StaffInvite.objects.get(pk=first.json()["id"]), "nv1").status_code == 201
    assert _accept(late, "nv2").status_code == 400
    assert User.objects.filter(tenant=tenant_a).count() == 2


def test_invite_refuses_a_name_that_differs_only_in_case(tenant_a, lan):
    assert _accept(_invite(tenant_a), "LAN.NGUYEN").status_code == 400


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="needs row locks")
def test_one_invite_link_makes_one_account_even_when_opened_at_once():
    tenant = TenantFactory()
    invite = _invite(tenant)

    def go(i):
        try:
            return _accept(invite, f"nguoi{i}").status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(5) as pool:
        codes = list(pool.map(go, range(5)))
    assert sorted(codes) == [201, 404, 404, 404, 404]
    assert User.objects.filter(tenant=tenant).count() == 1


# --- Operator creates a customer ---------------------------------------------------------


def test_operator_create_checks_name_password_and_email(tenant_a, lan):
    boss = UserFactory(tenant=tenant_a, role="owner", is_staff=True)
    client = auth_client(boss)
    body = {"tenant_name": "Shop", "username": "shop1", "password": PASSWORD}
    for bad, field in (
        ({"password": "12345678"}, "password"),
        ({"username": "lan.nguyen"}, "username"),
        ({"username": "có dấu cách"}, "username"),
        ({"email": "khong-phai-email"}, "email"),
        ({"tenant_name": "x" * 300}, "tenant_name"),
    ):
        r = client.post("/api/operator/tenants/", body | bad, format="json")
        assert r.status_code == 400 and field in r.json(), bad
    assert client.post("/api/operator/tenants/", body, format="json").status_code == 201
    assert Tenant.objects.filter(name="Shop").count() == 1
