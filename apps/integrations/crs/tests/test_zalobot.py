"""Zalobot pilot (website Zalo button -> CRS aitangtoc /api/public/zalobot), bộ não V5.12.

A small fake of the CRS route keeps the contract honest: one lead per conversation_ref,
idempotent event ids, read-back by ref. The real route lives in the CRS repo
(src/routes/api/public/zalobot.ts) with its own tests.
"""

import json

import httpx
import pytest
from django.utils import timezone

from apps.ai_engine import pipeline
from apps.ai_engine.prompt import REPLY_SCHEMA, build_stable_prompt
from apps.conversations.models import Conversation
from apps.integrations.crs import services
from apps.integrations.crs.adapters import CRSError, ZalobotAdapter, conversation_ref
from apps.integrations.crs.models import CRSLead, CRSSettings
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory

pytestmark = pytest.mark.django_db


class FakeCRS:
    """In-memory stand-in for /api/public/zalobot."""

    def __init__(self, *, drop_lead=False, fail=None):
        self.leads, self.events, self.tasks, self.calls = {}, set(), [], []
        self.drop_lead, self.fail = drop_lead, fail

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if request.headers.get("x-zalobot-key") != "zb-key":
            return httpx.Response(401, json={"ok": False, "error": "unauthorized"})
        if self.fail:
            return httpx.Response(self.fail, json={"ok": False, "error": "pilot_off"})
        if request.method == "GET":
            ref = request.url.params["ref"]
            lead = self.leads.get(ref)
            if lead is None or self.drop_lead:
                return httpx.Response(404, json={"ok": False, "error": "lead_not_found"})
            return httpx.Response(200, json={"ok": True, "lead": lead, "tasks": self.tasks})
        d = json.loads(request.content)
        ref, ev = d["conversation_ref"], d["event_id"]
        if d["event"] == "lead.upsert":
            if ref in self.leads:
                self.events.add(ev)
                return httpx.Response(
                    200, json={"ok": True, "duplicate": True, "lead_id": self.leads[ref]["id"]}
                )
            self.leads[ref] = {
                "id": f"L{len(self.leads) + 1}",
                "source": "zalobot",
                "test": "test_run" in d,
            }
            self.events.add(ev)
            return httpx.Response(201, json={"ok": True, "lead_id": self.leads[ref]["id"]})
        if ref not in self.leads:
            return httpx.Response(404, json={"ok": False, "error": "lead_not_found"})
        if ev in self.events:
            return httpx.Response(200, json={"ok": True, "duplicate": True})
        self.events.add(ev)
        self.tasks.append({"id": f"T{len(self.tasks) + 1}", "event": d["event"], "body": d})
        return httpx.Response(201, json={"ok": True, "task_id": self.tasks[-1]["id"]})


@pytest.fixture(autouse=True)
def _on(settings):
    settings.CRS_INTEGRATION_ENABLED = True
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.ZALOBOT_CRS_URL = "https://crs.example/api/public/zalobot"
    settings.ZALOBOT_CRS_KEY = "zb-key"


@pytest.fixture
def channel(tenant_a, settings):
    ch = ChannelFactory(tenant=tenant_a, status="active", mode="auto")
    settings.ZALOBOT_CHANNEL_IDS = [ch.pk]
    return ch


@pytest.fixture
def crs(monkeypatch):
    fake = FakeCRS()
    real = services.get_adapter

    def adapter(config, lead=None):
        a = real(config, lead)
        a.transport = httpx.MockTransport(fake)
        return a

    monkeypatch.setattr(services, "get_adapter", adapter)
    return fake


@pytest.fixture
def config(tenant_a):
    # The tenant keeps its own adapter: the pilot is chosen per channel, not per tenant.
    return CRSSettings.objects.create(
        tenant=tenant_a, enabled=True, adapter="external_leads", test_mode=False
    )


def _lead(tenant, channel, **kw):
    contact = kw.pop("contact", None) or ContactFactory(
        channel=channel, reply_permission="auto_reply"
    )
    conv = kw.pop("conversation", None) or ConversationFactory(contact=contact)
    fields = {
        "phone": "0900000001",
        "full_name": "Khách thử ZB",
        "company": "Công ty Thử",
        "department": "Nhân sự",
        "headcount": "40",
        "timeline": "Quý 1/2027",
        "source": "Zalo cá nhân",
        "captured_at": timezone.now(),
        "data_origin": "demo",
        **kw,
    }
    return CRSLead.objects.create(
        tenant=tenant, channel=channel, conversation=conv, contact=contact, **fields
    )


def test_body_has_own_ref_test_tag_and_pilot_fields(tenant_a, channel, config):
    lead = _lead(tenant_a, channel)
    body = ZalobotAdapter(config).lead_body(lead)
    assert body["event"] == "lead.upsert"
    assert (
        body["conversation_ref"]
        == conversation_ref(lead)
        == f"zl-t{tenant_a.pk}-ch{channel.pk}-cv{lead.conversation_id}"
    )
    assert body["test_run"] == f"zalo-ai-demo-{lead.pk}"
    assert body["department"] == "Nhân sự" and body["headcount"] == "40"
    real = _lead(tenant_a, channel, data_origin="real")
    assert "test_run" not in ZalobotAdapter(config).lead_body(real)


def test_push_is_read_back_and_resend_makes_no_second_lead(tenant_a, channel, config, crs):
    lead = _lead(tenant_a, channel)
    services.push_lead(lead.pk)
    lead.refresh_from_db()
    assert lead.status == CRSLead.Status.SENT and lead.crs_lead_id == "L1"
    assert [r.method for r in crs.calls] == ["POST", "GET"]  # write, then read back
    # Same callback again (new push of the same conversation): same CRS lead, no task.
    again = _lead(tenant_a, channel, conversation=lead.conversation, contact=lead.contact)
    services.push_lead(again.pk)
    again.refresh_from_db()
    assert again.crs_lead_id == "L1" and len(crs.leads) == 1 and crs.tasks == []


def test_ok_without_record_stays_pending_for_retry(tenant_a, channel, config, monkeypatch):
    fake = FakeCRS(drop_lead=True)
    real = services.get_adapter
    monkeypatch.setattr(services, "get_adapter", lambda c, lead=None: _with(real(c, lead), fake))
    monkeypatch.setattr(services, "_enqueue", lambda *a, **k: None)
    lead = _lead(tenant_a, channel)
    services.push_lead(lead.pk)
    lead.refresh_from_db()
    assert lead.status == CRSLead.Status.PENDING
    assert "readback" in lead.last_error


def _with(adapter, fake):
    adapter.transport = httpx.MockTransport(fake)
    return adapter


def test_pilot_off_keeps_the_lead_for_retry(tenant_a, channel, config, monkeypatch):
    real = services.get_adapter
    monkeypatch.setattr(
        services, "get_adapter", lambda c, lead=None: _with(real(c, lead), FakeCRS(fail=503))
    )
    monkeypatch.setattr(services, "_enqueue", lambda *a, **k: None)
    lead = _lead(tenant_a, channel)
    services.push_lead(lead.pk)
    lead.refresh_from_db()
    assert lead.status == CRSLead.Status.PENDING and lead.attempts == 1


def test_needs_key(tenant_a, settings, config):
    settings.ZALOBOT_CRS_KEY = ""
    with pytest.raises(CRSError) as exc:
        ZalobotAdapter(config)._headers()
    assert exc.value.retry is False


@pytest.mark.parametrize(
    "step,call_now,event",
    [
        ("human", False, "handoff.create"),
        ("quote", False, "handoff.create"),
        ("", True, "handoff.create"),
        ("booking", False, "booking.update"),
    ],
)
def test_handoff_once_then_ai_pauses(tenant_a, channel, config, crs, step, call_now, event):
    lead = _lead(tenant_a, channel, next_step=step, call_now=call_now)
    services.push_lead(lead.pk)
    lead.refresh_from_db()
    assert lead.handoff_status == "sent" and lead.crs_task_id == "T1"
    assert [t["event"] for t in crs.tasks] == [event]
    if event == "booking.update":
        assert crs.tasks[0]["body"]["status"] == "requested"  # never "confirmed" without a calendar
    conv = Conversation.objects.get(pk=lead.conversation_id)
    assert conv.takeover_active()  # sales took over: the AI stops in this chat
    services.zalobot_handoff(lead.pk)  # replayed: nothing new
    assert len(crs.tasks) == 1


def test_no_handoff_without_a_wish_or_after_decline(tenant_a, channel, config, crs):
    for step in ("", "declined"):
        lead = _lead(tenant_a, channel, next_step=step)
        services.push_lead(lead.pk)
        lead.refresh_from_db()
        assert lead.handoff_status == ""
    assert crs.tasks == []


def test_docs_sent_lists_only_approved_links_the_ai_sent(tenant_a, channel, config, settings):
    settings.ZALOBOT_DOC_OUTLINE_URL = "https://aitangtoc.com/de-cuong"
    settings.ZALOBOT_DOC_CHECKLIST_URL = "https://aitangtoc.com/checklist"
    lead = _lead(tenant_a, channel)
    MessageFactory(
        conversation=lead.conversation,
        direction="outbound",
        content="Đề cương: https://aitangtoc.com/de-cuong",
    )
    assert services.docs_sent(lead) == ["Đề cương đào tạo 1 trang"]


def test_later_booking_wish_on_merged_lead_hands_off(
    tenant_a, channel, config, crs, django_capture_on_commit_callbacks
):
    lead = _lead(tenant_a, channel)
    services.push_lead(lead.pk)
    msg = MessageFactory(conversation=lead.conversation, content="đặt lịch giúp em, sđt 0900000001")
    with django_capture_on_commit_callbacks(execute=True):
        services.capture_lead(
            lead.conversation,
            msg,
            {"wants_consultation": True, "next_step": "booking", "full_name": "Khách thử ZB"},
        )
    lead.refresh_from_db()
    assert lead.next_step == "booking" and lead.handoff_status == "sent"
    assert [t["event"] for t in crs.tasks] == ["booking.update"]


def test_prompt_rules_only_on_the_pilot_channel(tenant_a, channel, settings):
    other = ChannelFactory(tenant=tenant_a)
    assert "Zalobot pilot" in build_stable_prompt(tenant_a, channel)
    assert "Zalobot pilot" not in build_stable_prompt(tenant_a, other)
    text = build_stable_prompt(tenant_a, channel)
    assert "Ask one missing item per message" in text
    assert "never write a link" in text  # no approved document configured
    assert "never say the meeting is booked" in text
    settings.ZALOBOT_BOOKING_URL = "https://calendar.example/b2b"
    assert "https://calendar.example/b2b" in build_stable_prompt(tenant_a, channel)


def test_schema_asks_for_next_step_and_pilot_fields():
    lead = REPLY_SCHEMA["properties"]["lead"]
    assert lead["properties"]["next_step"]["enum"] == ["", "booking", "human", "quote", "declined"]
    for f in ("department", "headcount", "timeline", "next_step"):
        assert f in lead["required"]
    parsed = pipeline._lead(
        json.dumps(
            {"lead": {"wants_consultation": True, "next_step": "booking", "department": "Kế toán"}}
        )
    )
    assert parsed["next_step"] == "booking" and parsed["department"] == "Kế toán"
    assert (
        pipeline._lead(json.dumps({"lead": {"wants_consultation": True, "next_step": "hack"}}))[
            "next_step"
        ]
        == ""
    )


def test_pilot_channel_only(tenant_a, channel, config, crs, settings):
    """A lead from another channel of the same tenant keeps the tenant's own route."""
    other = ChannelFactory(tenant=tenant_a, status="active", mode="auto")
    lead = _lead(tenant_a, other, data_origin="real")
    assert services.test_mode(config, lead) is False  # tenant's own setting, not the pilot's
    assert services.get_adapter(config, lead).name == "external_leads"
    pilot = _lead(tenant_a, channel)
    assert services.get_adapter(config, pilot).name == "zalobot"
    settings.ZALOBOT_TEST_MODE = True
    assert services.test_mode(config, pilot) is True


def test_pilot_test_mode_holds_real_leads_only_on_the_pilot_channel(
    tenant_a, channel, config, crs, settings
):
    settings.ZALOBOT_TEST_MODE = True
    real = _lead(tenant_a, channel, data_origin="real")
    services.push_lead(real.pk)
    real.refresh_from_db()
    assert real.status == CRSLead.Status.HELD and crs.calls == []
    settings.ZALOBOT_TEST_MODE = False
    live = _lead(tenant_a, channel, data_origin="real", conversation=real.conversation)
    services.push_lead(live.pk)
    live.refresh_from_db()
    assert live.status == CRSLead.Status.SENT


def test_other_tenant_settings_never_used(tenant_a, tenant_b, channel, crs):
    CRSSettings.objects.create(
        tenant=tenant_b, enabled=True, adapter="external_leads", test_mode=False
    )
    lead = _lead(tenant_a, channel)
    services.push_lead(lead.pk)  # tenant_a has no CRS settings
    lead.refresh_from_db()
    assert lead.status == CRSLead.Status.HELD and crs.calls == []
