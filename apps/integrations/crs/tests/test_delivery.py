"""31/12/2026: every typed phone number is listed; owners set up e-mail / CRS / API keys."""

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.conversations.inbound import inbound_message_received
from apps.conversations.models import Message
from apps.integrations.crs import services
from apps.integrations.crs.adapters import CRSError, WebhookAdapter
from apps.integrations.crs.models import CRSLead, CRSSettings, LeadApiKey
from common.models import AuditLog
from tests.factories import (
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    MessageFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _on(settings):
    settings.CRS_INTEGRATION_ENABLED = True
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.AI_ENGINE_ENABLED = False  # the safety net must not depend on the AI


@pytest.fixture
def channel(tenant_a):
    return ChannelFactory(tenant=tenant_a, status="active")


@pytest.fixture
def conversation(channel):
    return ConversationFactory(contact=ContactFactory(channel=channel, display_name="Lan"))


@pytest.fixture
def owner(tenant_a):
    return UserFactory(tenant=tenant_a, role="owner", email="chu@example.com")


@pytest.fixture
def receive(django_capture_on_commit_callbacks):
    def go(conversation, text):
        message = MessageFactory(conversation=conversation, content=text, direction="inbound")
        with django_capture_on_commit_callbacks(execute=True):
            inbound_message_received.send(
                sender=Message,
                message=message,
                conversation=conversation,
                channel=conversation.channel,
            )
        return message

    return go


def test_typed_number_is_listed_without_any_setup(receive, conversation, client_a, settings):
    settings.CRS_INTEGRATION_ENABLED = False
    receive(conversation, "Gọi em số 0912 345 678 nhé")
    lead = CRSLead.objects.get()
    assert (lead.phone, lead.full_name, lead.status) == ("0912345678", "Lan", "saved")
    assert not mail.outbox
    assert client_a.get("/api/leads/").json()["count"] == 1


def test_same_number_again_or_no_number_adds_nothing(receive, conversation):
    receive(conversation, "0912345678")
    receive(conversation, "số em 0912.345.678 đó")
    receive(conversation, "đơn hàng 12345")
    assert CRSLead.objects.count() == 1


@pytest.mark.parametrize("kind", ["family", "friend", "colleague"])
def test_numbers_from_close_people_are_not_leads(receive, conversation, kind):
    conversation.contact.relationship_type = kind
    conversation.contact.save()
    receive(conversation, "số chú thợ điện 0912345678")
    assert not CRSLead.objects.exists()


def test_our_own_notice_is_not_a_lead(receive, conversation):
    receive(conversation, "🔔 Khách MỚI\nSĐT: 0912345678")
    assert not CRSLead.objects.exists()


def test_email_reaches_the_owner(receive, conversation, owner, settings):
    settings.PUBLIC_BASE_URL = "https://app.example"
    CRSSettings.objects.create(tenant=conversation.tenant, notify_email=True)
    receive(conversation, "0912345678")
    [sent] = mail.outbox
    assert sent.to == ["chu@example.com"]
    assert "0912345678" in sent.body and "https://app.example/app/#/leads" in sent.body
    assert services.recently_captured(conversation)


def test_listed_only_is_not_a_handover(receive, conversation):
    receive(conversation, "0912345678")
    assert not services.recently_captured(conversation)
    assert not services.lead_reaches_owner(conversation)


def test_backfill_lists_old_numbers_without_sending(conversation, client_a, owner):
    CRSSettings.objects.create(tenant=conversation.tenant, notify_email=True)
    MessageFactory(conversation=conversation, content="số 0912345678", direction="inbound")
    MessageFactory(conversation=conversation, content="+84 912 345 678", direction="inbound")
    MessageFactory(conversation=conversation, content="0987654321", direction="outbound")
    assert client_a.post("/api/leads/backfill/").json() == {"added": 1}
    assert client_a.post("/api/leads/backfill/").json() == {"added": 0}
    assert CRSLead.objects.get().status == "saved" and not mail.outbox


def test_backfill_stays_in_its_tenant(conversation, client_b):
    MessageFactory(conversation=conversation, content="0912345678", direction="inbound")
    assert client_b.post("/api/leads/backfill/").json() == {"added": 0}
    assert not CRSLead.objects.exists()


# --- settings ------------------------------------------------------------------------------

PUT = {
    "email_enabled": True,
    "email_recipients": "a@example.com; b@example.com",
    "webhook_enabled": True,
    "webhook_url": "https://8.8.8.8/hook",
    "webhook_secret": "s3cret",
}


def test_owner_sets_up_email_and_webhook(tenant_a, client_a, owner):
    assert client_a.get("/api/lead-delivery/").json()["email_enabled"] is False
    assert not CRSSettings.objects.exists()  # reading creates nothing
    body = client_a.put("/api/lead-delivery/", PUT, format="json").json()
    assert body["webhook_enabled"] and body["has_webhook_secret"]
    assert "webhook_secret" not in body
    config = CRSSettings.objects.get()
    assert (config.tenant, config.adapter, config.test_mode) == (tenant_a, "webhook", False)
    assert config.email_recipients == "a@example.com, b@example.com"
    assert AuditLog.objects.filter(action="lead_delivery.updated").exists()


@pytest.mark.parametrize(
    "change",
    [
        {"webhook_url": "https://127.0.0.1/hook"},
        {"webhook_url": "https://192.168.1.10/hook"},
        {"webhook_url": "http://8.8.8.8/hook"},
        {"webhook_url": ""},
        {"email_recipients": "khong-phai-email"},
        {"email_recipients": ",".join(f"a{i}@example.com" for i in range(6))},
    ],
)
def test_bad_settings_are_refused(client_a, change):
    assert client_a.put("/api/lead-delivery/", PUT | change, format="json").status_code == 400
    assert not CRSSettings.objects.exists()


def test_private_address_is_refused_again_when_sending(tenant_a):
    config = CRSSettings(tenant=tenant_a, adapter="webhook", webhook_url="https://10.0.0.5/h")
    with pytest.raises(CRSError) as err:
        WebhookAdapter(config)._send("lead.test", {})
    assert err.value.retry is False


def test_platform_connection_is_left_alone(tenant_a, client_a):
    CRSSettings.objects.create(tenant=tenant_a, enabled=True, adapter="external_leads")
    body = client_a.put("/api/lead-delivery/", PUT, format="json").json()
    assert body["managed"] is True and body["webhook_enabled"] is False
    config = CRSSettings.objects.get()
    assert config.adapter == "external_leads" and config.enabled and not config.webhook_url


def test_only_the_owner_changes_delivery(tenant_a, tenant_b, client_a, client_b):
    admin = _client(UserFactory(tenant=tenant_a, role="admin"))
    assert admin.get("/api/lead-delivery/").status_code == 200
    assert admin.put("/api/lead-delivery/", PUT, format="json").status_code == 403
    staff = _client(UserFactory(tenant=tenant_a, role="staff"))
    assert staff.get("/api/lead-delivery/").status_code == 403
    client_a.put("/api/lead-delivery/", PUT, format="json")
    assert client_b.get("/api/lead-delivery/").json()["webhook_url"] == ""


def test_test_buttons(client_a, owner, monkeypatch):
    assert client_a.post("/api/lead-delivery/test/", {"target": "webhook"}).json()["ok"] is False
    client_a.put("/api/lead-delivery/", PUT, format="json")
    assert client_a.post("/api/lead-delivery/test/", {"target": "email"}).json()["ok"]
    assert mail.outbox[0].to == ["a@example.com", "b@example.com"]
    events = []
    monkeypatch.setattr(WebhookAdapter, "_send", lambda self, event, data: events.append(event))
    assert client_a.post("/api/lead-delivery/test/", {"target": "webhook"}).json()["ok"]
    assert events == ["lead.test"]

    def fail(self, event, data):
        raise CRSError("http 404: secret page text")

    monkeypatch.setattr(WebhookAdapter, "_send", fail)
    answer = client_a.post("/api/lead-delivery/test/", {"target": "webhook"}).json()
    assert answer == {"ok": False, "detail": "CRS trả lỗi 404."}


# --- API keys and the read API --------------------------------------------------------------


def _client(user):
    from conftest import auth_client

    return auth_client(user)


def _tool(key):
    from rest_framework.test import APIClient

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {key}")
    return client


def _lead(tenant, phone, **extra):
    return CRSLead.objects.create(tenant=tenant, phone=phone, captured_at=timezone.now(), **extra)


def test_key_reads_only_its_own_tenant(tenant_a, tenant_b, client_a, client_b):
    mine = _lead(tenant_a, "0912345678", transcript="[..] Lan: chào")
    other = _lead(tenant_b, "0987654321")
    _lead(tenant_a, "0901111222", data_origin="demo")
    made = client_a.post("/api/lead-api-keys/", {"name": "AI của tôi"})
    assert made.status_code == 201
    key = made.json()["key"]
    stored = LeadApiKey.objects.get()
    assert key.startswith("zlv_") and key not in (stored.key_hash, stored.prefix)
    assert "key" not in client_a.get("/api/lead-api-keys/").json()[0]
    assert client_b.get("/api/lead-api-keys/").json() == []
    assert client_b.delete(f"/api/lead-api-keys/{stored.pk}/").status_code == 404

    tool = _tool(key)
    body = tool.get("/api/v1/leads/").json()
    assert [r["phone"] for r in body["results"]] == ["0912345678"]
    assert body["next_after_id"] == mine.pk
    assert "transcript" not in body["results"][0]
    assert tool.get(f"/api/v1/leads/?after_id={mine.pk}").json()["results"] == []
    assert tool.get(f"/api/v1/leads/{mine.pk}/").json()["transcript"]
    assert tool.get(f"/api/v1/leads/{other.pk}/").status_code == 404
    demo = tool.get("/api/v1/leads/?data_origin=demo").json()["results"]
    assert [r["phone"] for r in demo] == ["0901111222"]
    # the key opens nothing else
    assert tool.get("/api/leads/").status_code == 401


def test_since_and_bad_parameters(tenant_a, client_a):
    _lead(tenant_a, "0912345678")
    tool = _tool(client_a.post("/api/lead-api-keys/", {"name": "x"}).json()["key"])
    later = (timezone.now() + timedelta(days=1)).isoformat().replace("+", "%2B")
    assert tool.get(f"/api/v1/leads/?since={later}").json()["results"] == []
    for query in ("since=hom-qua", "since=2026-13-45T00:00:00", "after_id=abc", "limit=-1"):
        assert tool.get(f"/api/v1/leads/?{query}").status_code == 400


def test_revoked_wrong_or_locked_key_is_refused(tenant_a, client_a):
    made = client_a.post("/api/lead-api-keys/", {"name": "x"}).json()
    tool = _tool(made["key"])
    assert tool.get("/api/v1/leads/").status_code == 200
    assert _tool("zlv_sai").get("/api/v1/leads/").status_code in (401, 403)
    tenant_a.is_active = False
    tenant_a.save()
    assert tool.get("/api/v1/leads/").status_code in (401, 403)
    tenant_a.is_active = True
    tenant_a.save()
    assert client_a.delete(f"/api/lead-api-keys/{made['id']}/").status_code == 204
    assert tool.get("/api/v1/leads/").status_code in (401, 403)


def test_keys_are_owner_only_and_capped(tenant_a, client_a):
    admin = _client(UserFactory(tenant=tenant_a, role="admin"))
    assert admin.get("/api/lead-api-keys/").status_code == 403
    for i in range(5):
        assert client_a.post("/api/lead-api-keys/", {"name": f"k{i}"}).status_code == 201
    assert client_a.post("/api/lead-api-keys/", {"name": "k6"}).status_code == 400
