"""Phase 4: dashboard API, analytics, activity, real-time notifications, admin UI shell."""

import json
import re
from datetime import timedelta
from pathlib import Path

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.contrib.staticfiles import finders
from django.core import signing
from django.utils import timezone

from apps.ai_engine.models import AIReplyLog, LLMUsage
from apps.dashboard.notifications import TICKET_SALT, make_ticket, read_ticket, tenant_group
from apps.permissions.models import ApprovalQueue
from common.audit import log_action
from config.asgi import application
from tests.factories import (
    ApprovalFactory,
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    MessageFactory,
    UserFactory,
)


@pytest.fixture
def data_a(tenant_a):
    channel = ChannelFactory(tenant=tenant_a, status="active")
    contact = ContactFactory(channel=channel, consent_status="granted", consent_source="crs")
    conversation = ConversationFactory(contact=contact)
    inbound = MessageFactory(conversation=conversation)
    MessageFactory(conversation=conversation, direction="outbound", is_ai_generated=True)
    MessageFactory(
        conversation=conversation, direction="outbound", is_ai_generated=True, was_approved=True
    )
    AIReplyLog.objects.create(
        tenant=tenant_a,
        conversation=conversation,
        inbound_message=inbound,
        outcome="sent",
        confidence=0.8,
    )
    ApprovalFactory(message=inbound, conversation=conversation, owner_staff_ref="staff-01")
    LLMUsage.objects.create(
        tenant=tenant_a, provider="mock", model="m", input_tokens=100, output_tokens=20
    )
    return conversation


# --- Dashboard API ---------------------------------------------------------------------


@pytest.mark.django_db
def test_stats(client_a, client_b, owner_a, data_a):
    owner_a.staff_ref = "staff-01"
    owner_a.save()
    stats = client_a.get("/api/dashboard/stats/").json()
    assert stats["channels_active"] == 1 and stats["contacts_with_consent"] == 1
    assert stats["messages_in_today"] == 1 and stats["messages_out_today"] == 2
    assert stats["ai_auto_sent_today"] == 1
    assert stats["pending_approvals"] == 1 and stats["my_pending_approvals"] == 1
    assert stats["emergency_stop"] is False
    other = client_b.get("/api/dashboard/stats/").json()
    assert other["messages_in_today"] == 0 and other["pending_approvals"] == 0


@pytest.mark.django_db
def test_analytics(client_a, client_b, data_a):
    data = client_a.get("/api/dashboard/analytics/?days=7").json()
    assert len(data["days"]) == 7 and data["days"][-1] == timezone.localdate().isoformat()
    assert data["messages"]["inbound"][-1] == 1
    assert data["messages"]["ai_sent"][-1] == 1 and data["messages"]["approved_sent"][-1] == 1
    assert data["ai_outcomes"]["sent"] == 1 and data["ai_avg_confidence"] == 0.8
    assert data["approvals"]["pending"] == 1 and data["llm"]["input"] == 100
    assert data["messages_by_channel_type"] == {"zalo_oa": 3}
    assert len(client_a.get("/api/dashboard/analytics/?days=500").json()["days"]) == 90
    assert len(client_a.get("/api/dashboard/analytics/?days=abc").json()["days"]) == 7
    assert sum(client_b.get("/api/dashboard/analytics/").json()["messages"]["inbound"]) == 0


@pytest.mark.django_db
def test_approval_review_time(client_a, data_a):
    item = ApprovalQueue.objects.get()
    item.reviewed_at = item.created_at + timedelta(minutes=12)
    item.status = "approved"
    item.save()
    assert client_a.get("/api/dashboard/analytics/").json()["approval_median_minutes"] == 12.0


@pytest.mark.django_db
def test_activity(client_a, client_b, tenant_a, owner_a):
    log_action("ai.emergency_stop", tenant=tenant_a, user=owner_a)
    log_action("auth.login", tenant=tenant_a, user=owner_a)  # not shown in the feed
    log_action("ai.something_new", tenant=tenant_a)  # unknown ai.* -> shown with its code
    items = client_a.get("/api/dashboard/activity/?limit=10").json()["results"]
    assert [i["label"] for i in items] == ["ai.something_new", "Dừng khẩn cấp AI"]
    assert items[1]["user"] == owner_a.username
    assert client_a.get("/api/dashboard/activity/?limit=x").status_code == 200
    assert client_b.get("/api/dashboard/activity/").json()["results"] == []


@pytest.mark.django_db
def test_activity_translates_personal_channel_session_events(client_a, tenant_a, owner_a):
    # These used to fall through to the raw English action code in "Hoạt động gần đây"
    # on the owner's Hôm nay page (audit 28/12).
    for action in (
        "channel.personal_login_started",
        "channel.personal_login_failed",
        "channel.personal_logged_in",
        "channel.personal_session_refreshed",
        "channel.personal_session_restored",
    ):
        log_action(action, tenant=tenant_a, user=owner_a)
    labels = [
        i["label"] for i in client_a.get("/api/dashboard/activity/?limit=10").json()["results"]
    ]
    assert all(
        label.startswith(("Bắt đầu", "Đăng nhập", "Làm mới", "Khôi phục")) for label in labels
    )


def test_dashboard_requires_login(client):
    for path in ("stats", "analytics", "activity"):
        assert client.get(f"/api/dashboard/{path}/").status_code == 401
    assert client.post("/api/notifications/ticket/").status_code == 401


# --- Admin UI shell ------------------------------------------------------------------


def test_app_shell_and_static(client):
    response = client.get("/app/")
    assert response.status_code == 200
    assert "default-src 'self'" in response["Content-Security-Policy"]
    assert "script-src 'self'" in response["Content-Security-Policy"]
    assert 'lang="vi"' in response.content.decode()
    assert client.get("/").url == "/app/"
    for name in ("app.js", "app.css", "manifest.webmanifest"):
        assert finders.find(f"dashboard/{name}")


def test_app_shell_versions_assets_so_updates_bypass_browser_cache(client):
    from apps.dashboard.views import asset_version

    version = asset_version()
    assert len(version) == 12
    html = client.get("/app/").content.decode()
    assert f"dashboard/app.js?v={version}" in html
    assert f"dashboard/app.css?v={version}" in html


def test_app_icons_exist_and_are_linked(client):
    html = client.get("/app/").content.decode()
    version = re.search(r"app\.js\?v=(\w+)", html).group(1)
    for name in ("apple-touch-180", "head-32", "head-64"):
        assert f"dashboard/icons/zalova-{name}.png?v={version}" in html
    assert f"dashboard/manifest.webmanifest?v={version}" in html
    manifest = json.loads(Path(finders.find("dashboard/manifest.webmanifest")).read_text())
    for icon in manifest["icons"]:
        assert finders.find(f"dashboard/{icon['src']}")
    for name in ("head-96.png", "mascot.webp"):  # referenced from the page scripts
        assert finders.find(f"dashboard/icons/zalova-{name}")


# --- Real-time notifications -----------------------------------------------------------


@pytest.mark.django_db
def test_ticket_roundtrip(client_a, owner_a):
    ticket = client_a.post("/api/notifications/ticket/").json()
    assert ticket["ws_path"] == "/ws/notifications/" and ticket["expires_in"] == 60
    assert read_ticket(ticket["ticket"]) == {"u": owner_a.pk, "t": owner_a.tenant_id}
    assert read_ticket("forged") is None
    expired = signing.TimestampSigner(salt=TICKET_SALT)  # wrong format -> refused
    assert read_ticket(expired.sign("x")) is None


async def _connect(ticket):
    communicator = WebsocketCommunicator(
        application,
        f"/ws/notifications/?ticket={ticket}",
        headers=[(b"origin", b"http://localhost")],
    )
    connected, code = await communicator.connect()
    return communicator, connected, code


@pytest.mark.django_db(transaction=True)
def test_websocket_tenant_isolation_and_ping(tenant_a, tenant_b):
    user_a = UserFactory(tenant=tenant_a)
    user_b = UserFactory(tenant=tenant_b)

    async def scenario():
        comm_a, ok_a, _ = await _connect(make_ticket(user_a))
        comm_b, ok_b, _ = await _connect(make_ticket(user_b))
        assert ok_a and ok_b
        assert await comm_a.receive_json_from() == {"type": "hello"}
        assert await comm_b.receive_json_from() == {"type": "hello"}
        layer = get_channel_layer()
        await layer.group_send(
            tenant_group(tenant_a.pk), {"type": "notify", "event": {"type": "x", "id": 1}}
        )
        assert await comm_a.receive_json_from() == {"type": "x", "id": 1}
        assert await comm_b.receive_nothing()
        await comm_a.send_json_to({"type": "ping"})
        assert await comm_a.receive_json_from() == {"type": "pong"}
        await comm_a.disconnect()
        await comm_b.disconnect()

    async_to_sync(scenario)()


@pytest.mark.django_db(transaction=True)
def test_websocket_rejects_bad_tickets(tenant_a):
    inactive = UserFactory(tenant=tenant_a, is_active=False)

    async def scenario():
        for ticket in ("", "nonsense", make_ticket(inactive)):
            _, connected, _ = await _connect(ticket)
            assert not connected

    async_to_sync(scenario)()


@pytest.mark.django_db(transaction=True)
def test_model_events_are_broadcast(tenant_a):
    user = UserFactory(tenant=tenant_a)
    conversation = ConversationFactory(
        contact=ContactFactory(channel=ChannelFactory(tenant=tenant_a))
    )

    async def listen():
        comm, ok, _ = await _connect(make_ticket(user))
        assert ok and await comm.receive_json_from() == {"type": "hello"}
        return comm

    def create():
        message = MessageFactory(conversation=conversation)  # committed -> on_commit fires
        ApprovalFactory(message=message, conversation=conversation, contact=conversation.contact)

    async def scenario():
        comm = await listen()
        await sync_to_async(create)()
        events = [await comm.receive_json_from(timeout=2) for _ in range(2)]
        await comm.disconnect()
        return events

    events = async_to_sync(scenario)()
    assert events[0]["type"] == "message.inbound"
    assert events[0]["conversation_id"] == conversation.pk
    assert "content" not in events[0]  # never the message text
    assert events[1]["type"] == "approval.created" and events[1]["status"] == "pending"


# --- Đợt 2: demo toggle, one definition of "open", plan locks ---------------------------


@pytest.fixture
def demo_data(tenant_a):
    channel = ChannelFactory(tenant=tenant_a, status="active")
    contact = ContactFactory(channel=channel)
    real = ConversationFactory(contact=contact, is_hot_lead=True)
    demo = ConversationFactory(contact=contact, is_hot_lead=True, data_origin="demo")
    paused = ConversationFactory(contact=contact, status="paused", human_takeover=True)
    archived = ConversationFactory(contact=contact, status="archived", human_takeover=True)
    MessageFactory(conversation=real)
    MessageFactory(conversation=demo, data_origin="demo")
    return real, demo, paused, archived


@pytest.mark.django_db
def test_demo_hidden_by_default_and_switchable(client_a, client_b, demo_data):
    real, demo, *_ = demo_data
    stats = client_a.get("/api/dashboard/stats/").json()
    assert stats["show_demo"] is False and stats["hot_leads_open"] == 1
    assert stats["messages_in_today"] == 1
    assert client_a.get("/api/dashboard/analytics/?days=7").json()["messages"]["inbound"][-1] == 1
    ids = [c["id"] for c in client_a.get("/api/conversations/?open=1").json()["results"]]
    assert demo.id not in ids and real.id in ids

    assert client_a.patch(
        "/api/dashboard/preferences/", {"show_demo": True}, format="json"
    ).json() == {"show_demo": True}
    stats = client_a.get("/api/dashboard/stats/").json()
    assert stats["show_demo"] is True and stats["hot_leads_open"] == 2
    assert stats["messages_in_today"] == 2
    ids = [c["id"] for c in client_a.get("/api/conversations/?open=1").json()["results"]]
    assert demo.id in ids
    # The setting belongs to one tenant only.
    assert client_b.get("/api/dashboard/preferences/").json() == {"show_demo": False}


@pytest.mark.django_db
def test_preferences_validation_and_role(client_a, demo_data, tenant_a):
    assert (
        client_a.patch(
            "/api/dashboard/preferences/", {"show_demo": "yes"}, format="json"
        ).status_code
        == 400
    )
    viewer = UserFactory(tenant=tenant_a, role="viewer")
    from rest_framework.test import APIClient

    c = APIClient()
    c.force_authenticate(viewer)
    assert c.get("/api/dashboard/preferences/").status_code == 200
    assert (
        c.patch("/api/dashboard/preferences/", {"show_demo": True}, format="json").status_code
        == 403
    )


@pytest.mark.django_db
def test_open_conversations_match_the_list(client_a, demo_data):
    """Takeover / hot counts on "Hôm nay" and the inbox list (?open=1) use the same definition."""
    stats = client_a.get("/api/dashboard/stats/").json()
    listed = client_a.get("/api/conversations/?open=1&view=takeover").json()["results"]
    assert stats["conversations_taken_over"] == len(listed) == 1  # paused counts, archived does not
    hot = client_a.get("/api/conversations/?open=1&view=hot").json()["results"]
    assert stats["hot_leads_open"] == len(hot)


@pytest.mark.django_db
def test_plan_lock_on_export(client_a, tenant_a):
    quota = client_a.get("/api/ops/quota/").json()
    lock = quota["features"]["analytics_export"]
    assert lock["allowed"] is False and "Pro" in lock["hint"]
    assert client_a.get("/api/dashboard/analytics/export/").status_code == 403
    tenant_a.subscription_tier = "pro"
    tenant_a.save()
    assert client_a.get("/api/ops/quota/").json()["features"]["analytics_export"]["allowed"] is True
    assert client_a.get("/api/dashboard/analytics/export/").status_code == 200


@pytest.mark.django_db
def test_expired_takeover_is_not_counted(client_a, tenant_a):
    ch = ChannelFactory(tenant=tenant_a)
    contact = ContactFactory(channel=ch)
    now = timezone.now()
    ConversationFactory(
        contact=contact, human_takeover=True, takeover_until=now - timedelta(hours=1)
    )
    live = ConversationFactory(
        contact=contact, human_takeover=True, takeover_until=now + timedelta(minutes=10)
    )
    forever = ConversationFactory(contact=contact, human_takeover=True, takeover_until=None)
    assert client_a.get("/api/dashboard/stats/").json()["conversations_taken_over"] == 2
    rows = client_a.get("/api/conversations/?open=1&view=takeover").json()["results"]
    assert {r["id"] for r in rows} == {live.id, forever.id}
