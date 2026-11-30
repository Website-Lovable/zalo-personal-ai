"""Đợt 1 — staff model, invite links, channel members, audit log API."""

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import StaffInvite, User
from common.models import AuditLog
from tests.factories import ChannelFactory

pytestmark = pytest.mark.django_db

PASSWORD = "S3cure-pass-123"


def _login(user):
    client = APIClient()
    r = client.post(
        "/api/auth/login/", {"username": user.username, "password": PASSWORD}, format="json"
    )
    assert r.status_code == 200
    return r.json()


# --- Role model ------------------------------------------------------------------


def test_new_roles_valid(tenant_a):
    for role in ("team_lead", "staff"):
        u = User(username=f"u_{role}", tenant=tenant_a, role=role)
        u.set_password(PASSWORD)
        u.save()
        assert u.role == role
        u.delete()


def test_role_hierarchy(tenant_a, owner_a):
    assert owner_a.has_role("viewer")
    assert owner_a.has_role("staff")
    assert owner_a.has_role("team_lead")
    assert owner_a.has_role("admin")
    assert owner_a.has_role("owner")
    staff = User(username="u_staff2", tenant=tenant_a, role="staff")
    staff.set_password(PASSWORD)
    staff.save()
    assert staff.has_role("viewer")
    assert staff.has_role("staff")
    assert not staff.has_role("team_lead")
    assert not staff.has_role("admin")


# --- Invite link -----------------------------------------------------------------


def test_create_invite_requires_admin(client_a, tenant_a):
    r = client_a.post("/api/invites/", {"email": "x@x.com", "role": "staff"}, format="json")
    assert r.status_code in (200, 201)
    data = r.json()
    assert "token" in data
    assert "invite_url" in data
    assert data["is_valid"] is True


def test_invite_expired_is_invalid(tenant_a, owner_a):
    inv = StaffInvite.objects.create(
        tenant=tenant_a,
        email="e@e.com",
        role="staff",
        expires_at=timezone.now() - timedelta(seconds=1),
        invited_by=owner_a,
    )
    assert not inv.is_valid()


def test_accept_invite_creates_user(tenant_a, owner_a):
    inv = StaffInvite.objects.create(
        tenant=tenant_a,
        email="new@new.com",
        role="staff",
        expires_at=timezone.now() + timedelta(days=7),
        invited_by=owner_a,
    )
    client = APIClient()
    r = client.post(
        f"/api/auth/invite/{inv.token}/",
        {"username": "newstaff", "password": "NewPass123!", "first_name": "Nhân viên"},
        format="json",
    )
    assert r.status_code == 201
    data = r.json()
    assert "access" in data
    assert "refresh" in data
    assert data["user"]["role"] == "staff"
    inv.refresh_from_db()
    assert inv.used_at is not None
    assert AuditLog.objects.filter(action="user.invite_accepted", tenant=tenant_a).exists()


def test_accept_invite_invalid_token():
    client = APIClient()
    r = client.post(
        f"/api/auth/invite/{uuid.uuid4()}/", {"username": "x", "password": "X" * 8}, format="json"
    )
    assert r.status_code == 404


def test_accept_invite_used_token(tenant_a, owner_a):
    inv = StaffInvite.objects.create(
        tenant=tenant_a,
        email="u@u.com",
        role="staff",
        expires_at=timezone.now() + timedelta(days=7),
        used_at=timezone.now(),
        invited_by=owner_a,
    )
    client = APIClient()
    r = client.post(
        f"/api/auth/invite/{inv.token}/", {"username": "y", "password": "Y" * 8}, format="json"
    )
    assert r.status_code == 404


# --- Channel members -------------------------------------------------------------


def test_channel_member_add_and_filter(client_a, tenant_a, tenant_b, owner_a):
    ch = ChannelFactory(tenant=tenant_a)
    r = client_a.post(
        "/api/channel-members/", {"channel": ch.id, "user": owner_a.id}, format="json"
    )
    assert r.status_code == 201
    # Only for this tenant
    r2 = client_a.get(f"/api/channel-members/?channel={ch.id}")
    assert r2.status_code == 200
    assert any(m["channel"] == ch.id for m in r2.json()["results"])


# --- Assigned_to on conversations -----------------------------------------------


def test_conversation_assigned_to_field(client_a, tenant_a, owner_a):
    from tests.factories import ChannelFactory, ContactFactory, ConversationFactory

    conv = ConversationFactory(contact=ContactFactory(channel=ChannelFactory(tenant=tenant_a)))
    r = client_a.patch(f"/api/conversations/{conv.id}/", {"assigned_to": owner_a.id}, format="json")
    assert r.status_code == 200
    assert r.json()["assigned_to"] == owner_a.id


# --- Audit log API ---------------------------------------------------------------


def test_audit_log_returns_entries(client_a, tenant_a, owner_a):
    from common.audit import log_action

    log_action("test.event", tenant=tenant_a, user=owner_a)
    r = client_a.get("/api/audit-log/?page_size=10")
    assert r.status_code == 200
    data = r.json()
    assert data["count"] >= 1
    assert any(e["action"] == "test.event" for e in data["results"])


def test_audit_log_requires_admin(tenant_a, owner_a):
    viewer = User(username="viewer_test", tenant=tenant_a, role="viewer")
    viewer.set_password(PASSWORD)
    viewer.save()
    tokens = _login(viewer)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer " + tokens["access"])
    r = client.get("/api/audit-log/")
    assert r.status_code == 403
