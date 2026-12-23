"""Đợt 2 — extended analytics: hot leads, conversations, staff stats, channel stats, CSV export."""

import pytest
from rest_framework.test import APIClient

from tests.factories import ChannelFactory, ContactFactory, ConversationFactory

pytestmark = pytest.mark.django_db


# --- Overview stats ------------------------------------------------------------------


def test_overview_has_hot_leads_open(client_a, tenant_a):
    ch = ChannelFactory(tenant=tenant_a)
    conv = ConversationFactory(contact=ContactFactory(channel=ch))
    conv.is_hot_lead = True
    conv.status = "active"
    conv.save()
    r = client_a.get("/api/dashboard/stats/")
    assert r.status_code == 200
    assert r.json()["hot_leads_open"] >= 1


def test_overview_has_conversations_assigned(client_a, tenant_a, owner_a):
    ch = ChannelFactory(tenant=tenant_a)
    conv = ConversationFactory(contact=ContactFactory(channel=ch))
    conv.assigned_to = owner_a
    conv.status = "active"
    conv.save()
    r = client_a.get("/api/dashboard/stats/")
    assert r.status_code == 200
    assert r.json()["conversations_assigned"] >= 1


# --- Analytics timeseries -----------------------------------------------------------


def test_analytics_includes_new_fields(client_a):
    r = client_a.get("/api/dashboard/analytics/?days=7")
    assert r.status_code == 200
    data = r.json()
    assert "conversations" in data
    assert "created" in data["conversations"]
    assert "hot_leads" in data
    assert "hot_leads_total" in data
    assert "staff_stats" in data
    assert "channel_stats" in data


def test_analytics_days_length(client_a):
    for days in (7, 30, 90):
        r = client_a.get(f"/api/dashboard/analytics/?days={days}")
        assert r.status_code == 200
        data = r.json()
        assert len(data["days"]) == days
        assert len(data["conversations"]["created"]) == days
        assert len(data["hot_leads"]["hot_leads"]) == days


def test_analytics_hot_leads_counted(client_a, tenant_a):
    ch = ChannelFactory(tenant=tenant_a)
    conv = ConversationFactory(contact=ContactFactory(channel=ch))
    conv.is_hot_lead = True
    conv.save()
    r = client_a.get("/api/dashboard/analytics/?days=7")
    assert r.status_code == 200
    assert r.json()["hot_leads_total"] >= 1


def test_analytics_staff_stats(client_a, tenant_a, owner_a):
    ch = ChannelFactory(tenant=tenant_a)
    for _ in range(3):
        conv = ConversationFactory(contact=ContactFactory(channel=ch))
        conv.assigned_to = owner_a
        conv.save()
    r = client_a.get("/api/dashboard/analytics/?days=30")
    assert r.status_code == 200
    stats = r.json()["staff_stats"]
    assert any(s["username"] == owner_a.username for s in stats)
    row = next(s for s in stats if s["username"] == owner_a.username)
    assert row["total"] >= 3


def test_analytics_channel_stats(client_a, tenant_a):
    ChannelFactory(tenant=tenant_a)
    r = client_a.get("/api/dashboard/analytics/?days=30")
    assert r.status_code == 200
    assert isinstance(r.json()["channel_stats"], list)


# --- CSV export ---------------------------------------------------------------------


def test_analytics_export_csv_requires_admin(tenant_a, owner_a):
    from apps.accounts.models import User

    viewer = User(username="viewer_csv", tenant=tenant_a, role="viewer")
    viewer.set_password("S3cure-pass-123")
    viewer.save()
    client = APIClient()
    from rest_framework_simplejwt.tokens import RefreshToken

    token = RefreshToken.for_user(viewer).access_token
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    r = client.get("/api/dashboard/analytics/export/?days=7")
    assert r.status_code == 403


def test_analytics_export_csv_ok(client_a, tenant_a):
    # CSV export is a Pro feature since Đợt 2 (common.limits.FEATURE_MIN_TIER).
    tenant_a.subscription_tier = "pro"
    tenant_a.save()
    r = client_a.get("/api/dashboard/analytics/export/?days=7")
    assert r.status_code == 200
    assert "text/csv" in r["Content-Type"]
    lines = r.content.decode().strip().splitlines()
    assert lines[0] == "date,inbound,ai_sent,approved_sent,conversations_created,hot_leads"
    assert len(lines) == 8  # header + 7 days
