"""Admin UI quick fixes (Đợt 0): closed signup, logout revokes refresh, server-side search,
newest messages first. All changes are additive; old clients keep working."""

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from common.models import AuditLog
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory

pytestmark = pytest.mark.django_db

PASSWORD = "S3cure-pass-123"


def _login(user):
    client = APIClient()
    response = client.post(
        "/api/auth/login/", {"username": user.username, "password": PASSWORD}, format="json"
    )
    assert response.status_code == 200
    return response.json()


@override_settings(SELF_SIGNUP_ENABLED=False)
def test_register_is_closed_by_default():
    response = APIClient().post(
        "/api/auth/register/",
        {
            "tenant_name": "Shop",
            "username": "stranger",
            "email": "s@example.com",
            "password": PASSWORD,
        },
        format="json",
    )
    assert response.status_code == 404


def test_logout_revokes_refresh_token(owner_a):
    tokens = _login(owner_a)
    client = APIClient()
    assert (
        client.post("/api/auth/logout/", {"refresh": tokens["refresh"]}, format="json").status_code
        == 204
    )
    refreshed = client.post(
        "/api/auth/refresh-token/", {"refresh": tokens["refresh"]}, format="json"
    )
    assert refreshed.status_code == 401
    assert AuditLog.objects.filter(action="auth.logout", user=owner_a).exists()


def test_logout_is_idempotent_and_tolerates_garbage():
    client = APIClient()
    assert client.post("/api/auth/logout/", {}, format="json").status_code == 204
    assert (
        client.post("/api/auth/logout/", {"refresh": "not-a-token"}, format="json").status_code
        == 204
    )


def test_refresh_still_works_without_logout(owner_a):
    tokens = _login(owner_a)
    response = APIClient().post(
        "/api/auth/refresh-token/", {"refresh": tokens["refresh"]}, format="json"
    )
    assert response.status_code == 200


def test_contact_search_is_server_side_and_tenant_scoped(client_a, tenant_a, tenant_b):
    channel = ChannelFactory(tenant=tenant_a)
    ContactFactory(channel=channel, display_name="Nguyễn Văn Minh")
    for i in range(60):  # more than one page: search must not depend on the first page
        ContactFactory(channel=channel, display_name=f"Khách {i:03d}")
    ContactFactory(channel=ChannelFactory(tenant=tenant_b), display_name="Minh khác tenant")

    found = client_a.get("/api/contacts/?search=Minh").json()
    assert [c["display_name"] for c in found["results"]] == ["Nguyễn Văn Minh"]

    first = client_a.get("/api/contacts/").json()
    assert first["count"] == 61 and first["next"]


def test_conversation_search_by_contact_name(client_a, tenant_a, tenant_b):
    channel = ChannelFactory(tenant=tenant_a)
    target = ConversationFactory(contact=ContactFactory(channel=channel, display_name="Chị Lan"))
    ConversationFactory(contact=ContactFactory(channel=channel, display_name="Anh Hùng"))
    ConversationFactory(
        contact=ContactFactory(channel=ChannelFactory(tenant=tenant_b), display_name="Chị Lan B")
    )
    found = client_a.get("/api/conversations/?search=Lan").json()
    assert [c["id"] for c in found["results"]] == [target.id]


def test_messages_latest_returns_newest_page_in_order(client_a, tenant_a):
    conv = ConversationFactory(contact=ContactFactory(channel=ChannelFactory(tenant=tenant_a)))
    msgs = [MessageFactory(conversation=conv, content=f"m{i}") for i in range(5)]

    default = client_a.get(f"/api/conversations/{conv.id}/messages/?page_size=2").json()
    assert [m["content"] for m in default["results"]] == ["m0", "m1"]  # unchanged behaviour

    latest = client_a.get(f"/api/conversations/{conv.id}/messages/?latest=1&page_size=2").json()
    assert [m["content"] for m in latest["results"]] == ["m3", "m4"]
    assert len(msgs) == 5
