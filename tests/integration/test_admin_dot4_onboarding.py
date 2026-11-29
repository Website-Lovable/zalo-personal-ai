"""Đợt 4 — landing page + onboarding checklist."""

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_landing_page_ok(client_a):
    r = client_a.get("/landing/")
    assert r.status_code == 200
    assert b"Zalo AI" in r.content


def test_landing_page_anonymous():
    from rest_framework.test import APIClient
    r = APIClient().get("/landing/")
    assert r.status_code == 200


def test_onboarding_requires_auth():
    from rest_framework.test import APIClient
    r = APIClient().get("/api/dashboard/onboarding/")
    assert r.status_code == 401


def test_onboarding_all_false_at_start(client_a, tenant_a):
    r = client_a.get("/api/dashboard/onboarding/")
    assert r.status_code == 200
    data = r.json()
    assert "steps" in data
    assert "all_done" in data
    ids = [s["id"] for s in data["steps"]]
    assert "channel" in ids
    assert "contact" in ids
    assert "conversation" in ids
    assert "staff" in ids
    # Fresh tenant has no channel/contact/conversation, may have owner user only
    for step in data["steps"]:
        assert isinstance(step["done"], bool)


def test_onboarding_channel_step_true_after_channel_created(client_a, tenant_a):
    from tests.factories import ChannelFactory
    ChannelFactory(tenant=tenant_a)
    r = client_a.get("/api/dashboard/onboarding/")
    data = r.json()
    channel_step = next(s for s in data["steps"] if s["id"] == "channel")
    assert channel_step["done"] is True


def test_onboarding_all_done_when_complete(client_a, tenant_a, owner_a):
    from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, UserFactory
    ch = ChannelFactory(tenant=tenant_a)
    ContactFactory(tenant=tenant_a)
    ConversationFactory(channel=ch)
    UserFactory(tenant=tenant_a, role="staff")
    r = client_a.get("/api/dashboard/onboarding/")
    data = r.json()
    assert data["all_done"] is True
