"""Operator console: disable (soft) or permanently delete a tenant (platform staff only)."""

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import Tenant, User
from apps.channels.models import Channel, ChannelRiskAcknowledgement
from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
from apps.contacts.models import Contact
from apps.conversations.models import Conversation, Message
from apps.conversations.services import ReplyNotAllowed, dispatch_reply
from apps.permissions import checker
from common.models import AuditLog
from conftest import auth_client
from tests.factories import (
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    MessageFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _reset_fake():
    FakePersonalAdapter.reset()
    yield
    FakePersonalAdapter.reset()


@pytest.fixture
def operator(tenant_a):
    return UserFactory(tenant=tenant_a, role="owner", is_staff=True)


@pytest.fixture
def abc(tenant_b, owner_b):
    """Customer tenant with a live personal channel, staff, contacts and history."""
    tenant_b.name = "Công ty ABC"
    tenant_b.save()
    UserFactory(tenant=tenant_b, role="staff")
    channel = ChannelFactory(
        tenant=tenant_b,
        channel_type="zalo_personal",
        status=Channel.Status.ACTIVE,
        session_data="fake-session",
    )
    ChannelRiskAcknowledgement.objects.create(
        tenant=tenant_b,
        channel=channel,
        acknowledged_by=owner_b,
        full_name="Chủ ABC",
        statement_text="...",
    )
    FakePersonalAdapter.live.add(channel.pk)
    MessageFactory(conversation=ConversationFactory(contact=ContactFactory(channel=channel)))
    return tenant_b


def url(tenant):
    return f"/api/operator/tenants/{tenant.pk}/"


@override_settings(ZALO_PERSONAL_UNOFFICIAL_ENABLED=True)
def test_operator_deletes_tenant_and_all_its_data(operator, abc, tenant_a):
    keep = ChannelFactory(tenant=tenant_a)
    channel_ids = list(Channel.objects.filter(tenant=abc).values_list("pk", flat=True))

    response = auth_client(operator).delete(url(abc), {"confirm_name": "Công ty ABC"}, "json")

    assert response.status_code == 204
    assert not Tenant.objects.filter(pk=abc.pk).exists()
    assert not User.objects.filter(tenant_id=abc.pk).exists()
    assert not Channel.objects.filter(tenant_id=abc.pk).exists()
    assert not Contact.objects.filter(tenant_id=abc.pk).exists()
    assert not Conversation.objects.filter(tenant_id=abc.pk).exists()
    assert not Message.objects.filter(conversation__tenant_id=abc.pk).exists()
    assert not FakePersonalAdapter.live & set(channel_ids)  # Zalo session stopped first
    # Other tenants untouched; audit kept in the operator's tenant.
    assert Channel.objects.filter(pk=keep.pk).exists()
    entry = AuditLog.objects.get(action="operator.tenant_deleted")
    assert entry.tenant_id == tenant_a.pk and entry.user_id == operator.pk
    assert entry.changes["name"] == "Công ty ABC" and entry.changes["conversations"] == 1


def test_wrong_confirmation_name_is_refused(operator, abc):
    client = auth_client(operator)
    for body in ({}, {"confirm_name": "Cong ty ABC"}, {"confirm_name": "cong-ty-abc"}):
        assert client.delete(url(abc), body, "json").status_code == 400
    assert Tenant.objects.filter(pk=abc.pk).exists()
    assert Channel.objects.filter(tenant=abc, deleted_at__isnull=True).exists()


def test_tenant_owner_without_staff_flag_cannot_delete_any_tenant(owner_a, abc, tenant_a):
    client = auth_client(owner_a)
    assert client.delete(url(abc), {"confirm_name": abc.name}, "json").status_code == 403
    assert client.delete(url(tenant_a), {"confirm_name": tenant_a.name}, "json").status_code == 403
    assert Tenant.objects.filter(pk__in=[abc.pk, tenant_a.pk]).count() == 2


def test_operator_cannot_delete_own_tenant(operator, tenant_a):
    response = auth_client(operator).delete(url(tenant_a), {"confirm_name": tenant_a.name}, "json")
    assert response.status_code == 400
    assert Tenant.objects.filter(pk=tenant_a.pk).exists()


def test_tenant_holding_a_platform_staff_account_is_protected(operator, tenant_b):
    UserFactory(tenant=tenant_b, is_staff=True)
    response = auth_client(operator).delete(url(tenant_b), {"confirm_name": tenant_b.name}, "json")
    assert response.status_code == 400
    assert Tenant.objects.filter(pk=tenant_b.pk).exists()


def test_unknown_tenant_is_404(operator):
    assert (
        auth_client(operator).delete("/api/operator/tenants/99999/", {}, "json").status_code == 404
    )


# --- Disable / re-enable (soft) ---------------------------------------------------------


def test_operator_disables_and_reenables_tenant(operator, abc, owner_b):
    client = auth_client(operator)
    response = client.patch(url(abc), {"is_active": False}, "json")
    assert response.status_code == 200 and response.json()["is_active"] is False
    abc.refresh_from_db()
    assert abc.is_active is False
    # Data and Zalo session are kept.
    assert Channel.objects.filter(tenant=abc, deleted_at__isnull=True).exists()
    assert AuditLog.objects.filter(action="operator.tenant_disabled", tenant=abc).exists()

    # Users of the disabled tenant cannot log in nor use the API.
    owner_b.set_password("Secret-pass-123")
    owner_b.save()
    login = APIClient().post(
        "/api/auth/login/", {"username": owner_b.username, "password": "Secret-pass-123"}, "json"
    )
    assert login.status_code == 403
    assert "vô hiệu hóa" in login.json()["detail"]
    assert auth_client(owner_b).get("/api/contacts/").status_code == 403

    assert client.patch(url(abc), {"is_active": True}, "json").status_code == 200
    abc.refresh_from_db()
    assert abc.is_active is True
    assert AuditLog.objects.filter(action="operator.tenant_enabled", tenant=abc).exists()
    login = APIClient().post(
        "/api/auth/login/", {"username": owner_b.username, "password": "Secret-pass-123"}, "json"
    )
    assert login.status_code == 200


def test_disabled_tenant_never_sends_a_reply(abc):
    conversation = Conversation.objects.filter(tenant=abc).first()
    abc.is_active = False
    abc.save()
    conversation.refresh_from_db()
    assert checker.skip_reason(conversation) == "tenant_inactive"
    with pytest.raises(ReplyNotAllowed):
        dispatch_reply(conversation, "xin chào")


def test_disable_rules(operator, owner_a, abc, tenant_a, tenant_b):
    client = auth_client(operator)
    assert client.patch(url(abc), {"is_active": "no"}, "json").status_code == 400
    assert client.patch(url(tenant_a), {"is_active": False}, "json").status_code == 400
    assert auth_client(owner_a).patch(url(abc), {"is_active": False}, "json").status_code == 403
    assert (
        client.patch("/api/operator/tenants/99999/", {"is_active": False}, "json").status_code
        == 404
    )
    abc.refresh_from_db()
    tenant_a.refresh_from_db()
    assert abc.is_active and tenant_a.is_active


def test_list_marks_protected_tenants(operator, abc, tenant_a):
    rows = {
        r["id"]: r for r in auth_client(operator).get("/api/operator/tenants/").json()["results"]
    }
    assert rows[tenant_a.pk]["protected"] is True
    assert rows[abc.pk]["protected"] is False
