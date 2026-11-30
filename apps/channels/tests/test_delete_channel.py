"""Owner deletes (archives) a channel: session stopped first, history kept, limit freed."""

import pytest
from django.test import override_settings

from apps.channels.models import Channel, ChannelRiskAcknowledgement
from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
from apps.conversations.models import Conversation
from common.models import AuditLog
from conftest import auth_client
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _reset_fake():
    FakePersonalAdapter.reset()
    yield
    FakePersonalAdapter.reset()


@pytest.fixture
def live_personal(tenant_a, owner_a):
    channel = ChannelFactory(
        tenant=tenant_a,
        channel_type="zalo_personal",
        name="Zalo của chủ",
        status=Channel.Status.ACTIVE,
        session_data="fake-session",
    )
    ChannelRiskAcknowledgement.objects.create(
        tenant=tenant_a,
        channel=channel,
        acknowledged_by=owner_a,
        full_name="Nguyễn Văn Chủ",
        statement_text="...",
    )
    FakePersonalAdapter.live.add(channel.pk)
    return channel


def test_admin_and_viewer_cannot_delete_channel(admin_a, viewer_a, tenant_a):
    channel = ChannelFactory(tenant=tenant_a)
    for user in (admin_a, viewer_a):
        assert auth_client(user).delete(f"/api/channels/{channel.pk}/").status_code == 403
    channel.refresh_from_db()
    assert channel.deleted_at is None and channel.is_active


def test_owner_cannot_delete_other_tenant_channel(client_a, tenant_b):
    channel = ChannelFactory(tenant=tenant_b)
    assert client_a.delete(f"/api/channels/{channel.pk}/").status_code == 404
    channel.refresh_from_db()
    assert channel.deleted_at is None


@override_settings(ZALO_PERSONAL_UNOFFICIAL_ENABLED=True)
def test_delete_personal_channel_stops_session_and_keeps_history(client_a, live_personal):
    conversation = ConversationFactory(contact=ContactFactory(channel=live_personal))

    assert client_a.delete(f"/api/channels/{live_personal.pk}/").status_code == 204

    assert live_personal.pk not in FakePersonalAdapter.live  # sidecar session ended
    live_personal.refresh_from_db()
    assert live_personal.deleted_at is not None
    assert live_personal.is_active is False
    assert live_personal.status == Channel.Status.DISCONNECTED
    assert live_personal.session_data == ""
    # History and the written risk acknowledgement are kept.
    assert Conversation.objects.filter(pk=conversation.pk).exists()
    assert live_personal.risk_acknowledgements.exists()
    actions = list(
        AuditLog.objects.filter(object_id=str(live_personal.pk))
        .order_by("id")
        .values_list("action", flat=True)
    )
    assert "channel.personal_logged_out" in actions
    assert "channel.deleted" in actions
    assert actions.index("channel.personal_logged_out") < actions.index("channel.deleted")


def test_deleted_channel_is_hidden_and_frees_plan_limit(client_a, tenant_a):
    first = ChannelFactory(tenant=tenant_a, status="active", access_token="tok")
    ChannelFactory(tenant=tenant_a)
    # Basic plan: 2 channels max.
    create = {"channel_type": "zalo_bot", "name": "Bot mới"}
    assert client_a.post("/api/channels/", create, format="json").status_code == 400
    assert client_a.get("/api/plan/").json()["usage"]["channels"] == 2

    assert client_a.delete(f"/api/channels/{first.pk}/").status_code == 204

    first.refresh_from_db()
    assert first.access_token == ""
    ids = [c["id"] for c in client_a.get("/api/channels/").json()["results"]]
    assert first.pk not in ids
    assert client_a.get(f"/api/channels/{first.pk}/").status_code == 404
    assert client_a.get(f"/api/personal-channels/{first.pk}/").status_code == 404
    assert client_a.get("/api/plan/").json()["usage"]["channels"] == 1
    assert client_a.post("/api/channels/", create, format="json").status_code == 201


def test_deleted_channel_cannot_be_deleted_twice(client_a, tenant_a):
    channel = ChannelFactory(tenant=tenant_a)
    assert client_a.delete(f"/api/channels/{channel.pk}/").status_code == 204
    assert client_a.delete(f"/api/channels/{channel.pk}/").status_code == 404


def test_deleting_bot_channel_removes_webhook(client_a, bot_channel, fake_zalo):
    assert client_a.delete(f"/api/channels/{bot_channel.pk}/").status_code == 204
    bot_channel.refresh_from_db()
    assert bot_channel.deleted_at is not None
    assert bot_channel.access_token == "" and bot_channel.webhook_secret == ""
