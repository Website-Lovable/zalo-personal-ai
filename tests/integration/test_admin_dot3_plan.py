"""Đợt 3 — plan limits, PlanView, OperatorTenantsView."""

import pytest
from django.test import override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import Tenant, User
from common.limits import check_limit, get_limits

pytestmark = pytest.mark.django_db

PASSWORD = "S3cure-pass-123"


# --- Unit tests for limits -----------------------------------------------------------

def test_get_limits_basic():
    t = Tenant(subscription_tier="basic", settings={})
    lim = get_limits(t)
    assert lim["max_channels"] == 2
    assert lim["max_users"] == 5


def test_get_limits_pro():
    t = Tenant(subscription_tier="pro", settings={})
    lim = get_limits(t)
    assert lim["max_channels"] == 10


def test_get_limits_settings_override():
    t = Tenant(subscription_tier="basic", settings={"limits": {"max_channels": 99}})
    lim = get_limits(t)
    assert lim["max_channels"] == 99


def test_check_limit_ok(tenant_a):
    tenant_a.subscription_tier = "pro"
    ok, msg = check_limit(tenant_a, "channels", 5)
    assert ok
    assert msg == ""


def test_check_limit_exceeded(tenant_a):
    tenant_a.subscription_tier = "basic"
    ok, msg = check_limit(tenant_a, "channels", 2)
    assert not ok
    assert "2" in msg


# --- Plan API -----------------------------------------------------------------------

def test_plan_view_returns_tier(client_a, tenant_a):
    r = client_a.get("/api/plan/")
    assert r.status_code == 200
    data = r.json()
    assert "tier" in data
    assert "limits" in data
    assert "usage" in data
    assert "channels" in data["usage"]
    assert "users" in data["usage"]
    assert "contacts" in data["usage"]


def test_plan_view_requires_auth():
    r = APIClient().get("/api/plan/")
    assert r.status_code == 401


# --- Channel limit enforcement -------------------------------------------------------

def test_channel_create_blocked_when_limit_reached(client_a, tenant_a):
    # Set basic tier (max 2 channels) and create 2 channels first
    tenant_a.subscription_tier = "basic"
    tenant_a.settings = {}
    tenant_a.save()
    from tests.factories import ChannelFactory
    ChannelFactory(tenant=tenant_a)
    ChannelFactory(tenant=tenant_a)
    r = client_a.post("/api/channels/", {"name": "Chan 3", "channel_type": "zalo_oa", "mode": "auto"}, format="json")
    assert r.status_code == 400
    assert "giới hạn" in str(r.json()).lower() or "max" in str(r.json()).lower() or "gói" in str(r.json()).lower()


def test_channel_create_allowed_under_limit(client_a, tenant_a):
    tenant_a.subscription_tier = "pro"
    tenant_a.settings = {}
    tenant_a.save()
    from tests.factories import ChannelFactory
    ChannelFactory(tenant=tenant_a)
    r = client_a.post("/api/channels/", {"name": "Chan 2", "channel_type": "zalo_oa", "mode": "auto"}, format="json")
    assert r.status_code in (200, 201)


# --- User limit enforcement ----------------------------------------------------------

def test_user_create_blocked_when_limit_reached(client_a, tenant_a, owner_a):
    tenant_a.subscription_tier = "basic"
    tenant_a.settings = {"limits": {"max_users": 1}}
    tenant_a.save()
    r = client_a.post("/api/users/", {"username": "extra_user", "password": "Pass123!", "role": "viewer"}, format="json")
    assert r.status_code == 400


# --- Operator console ----------------------------------------------------------------

def test_operator_console_requires_staff(client_a):
    r = client_a.get("/api/operator/tenants/")
    assert r.status_code == 403


def test_operator_console_accessible_to_staff(tenant_a, owner_a):
    owner_a.is_staff = True
    owner_a.save()
    client = APIClient()
    token = RefreshToken.for_user(owner_a).access_token
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    r = client.get("/api/operator/tenants/")
    assert r.status_code == 200
    data = r.json()
    assert "count" in data
    assert "results" in data
    assert any(t["name"] == tenant_a.name for t in data["results"])
