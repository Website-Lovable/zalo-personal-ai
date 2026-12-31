import datetime
import json

import httpx
import pytest
from django.core import mail
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from apps.ai_engine import pipeline
from apps.ai_engine.llm import MockProvider
from apps.ai_engine.prompt import REPLY_SCHEMA, build_stable_prompt
from apps.channels.providers.mock import MockChannelProvider
from apps.integrations.crs import services
from apps.integrations.crs.adapters import CRSError, ExternalLeadsAdapter, WebhookAdapter
from apps.integrations.crs.models import CRSLead, CRSSettings
from common.models import AuditLog
from tests.factories import (
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    MessageFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db

LEAD = {
    "wants_consultation": True,
    "gave_phone": True,
    "call_now": False,
    "full_name": "Chị Lan",
    "company": "Spa Lan",
    "role": "Chủ spa",
    "need_group": "Trợ lý AI bán hàng",
    "field": "Spa",
    "scale": "3 chi nhánh",
    "problem": "Trả lời tin nhắn khách bằng AI",
    "summary": "Chuỗi spa muốn AI trả lời tin nhắn",
}


@pytest.fixture(autouse=True)
def _on(settings):
    settings.CRS_INTEGRATION_ENABLED = True
    settings.CELERY_TASK_ALWAYS_EAGER = True
    # The fake CRS addresses here do not resolve; the address check has its own test.
    settings.CRS_WEBHOOK_ALLOW_PRIVATE = True


@pytest.fixture
def channel(tenant_a):
    return ChannelFactory(tenant=tenant_a, status="active", mode="auto")


@pytest.fixture
def conversation(channel):
    contact = ContactFactory(channel=channel, reply_permission="auto_reply", display_name="Lan")
    return ConversationFactory(contact=contact)


@pytest.fixture
def config(tenant_a, channel):
    owner_contact = ContactFactory(channel=channel, zalo_user_id="owner-zalo")
    MessageFactory(
        conversation=ConversationFactory(contact=owner_contact), content="hi", tenant=tenant_a
    )
    return CRSSettings.objects.create(
        tenant=tenant_a,
        enabled=True,
        test_mode=False,
        notify_channel=channel,
        notify_zalo_user_id="owner-zalo",
    )


def _say(conversation, text, direction="inbound"):
    return MessageFactory(conversation=conversation, content=text, direction=direction)


@pytest.fixture
def process(django_capture_on_commit_callbacks):
    """Process an inbound message and run what it queued after commit (the CRS push)."""

    def go(message):
        with django_capture_on_commit_callbacks(execute=True):
            return pipeline.process_inbound_message(message.pk)

    return go


@pytest.fixture
def llm(monkeypatch):
    provider = MockProvider(model="mock", canned_reply="Dạ em ghi nhận ạ", canned_json={})

    def use(**fields):
        provider.canned_json = fields
        return provider

    monkeypatch.setattr(pipeline, "get_llm_provider", lambda kind="main", tenant=None: provider)
    monkeypatch.setattr(
        "apps.memory.services.get_llm_provider", lambda kind="main", tenant=None: provider
    )
    monkeypatch.setattr(
        pipeline,
        "generate_with_fallback",
        lambda kind="main", tenant=None, messages=(), **kwargs: (
            provider.generate(messages, **kwargs),
            "platform",
        ),
    )
    return use


# --- code-only parts --------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("0912 345 678", "0912345678"),
        ("+84 912.345.678", "0912345678"),
        ("84912345678", "0912345678"),
        ("028 3823 4567", "02838234567"),
        ("12345", ""),
        ("0012345678", ""),
    ],
)
def test_normalize_phone(raw, expected):
    assert services.normalize_phone(raw) == expected


def test_find_phone_takes_latest_and_ignores_short_numbers():
    texts = ["số cũ 0901 111 222", "3 chi nhánh, 25 người", "gọi em số 0987-654-321 nhé"]
    assert services.find_phone(texts) == "0987654321"
    assert services.find_phone(["mã đơn 12345"]) == ""


def test_schema_and_prompt_ask_for_lead_without_extra_call(tenant_a):
    assert "lead" in REPLY_SCHEMA["required"]
    assert REPLY_SCHEMA["properties"]["lead"]["additionalProperties"] is False
    assert "Never guess or invent a lead field" in build_stable_prompt(tenant_a)


def test_parse_lead_only_when_consultation_wanted():
    assert pipeline._lead(json.dumps({"lead": LEAD}))["field"] == "Spa"
    assert pipeline._lead(json.dumps({"lead": {**LEAD, "wants_consultation": False}})) == {}
    assert pipeline._lead(json.dumps({"lead": None})) == {}
    assert pipeline._lead("not json") == {}


# --- capture through the reply pipeline ------------------------------------------------


def test_reply_call_captures_and_pushes_lead_once(process, llm, config, conversation):
    _say(conversation, "Bên em là spa 3 chi nhánh, muốn dùng AI")
    message = _say(conversation, "Số em 0912 345 678, anh tư vấn giúp em")
    provider = llm(lead=LEAD)
    result = process(message)
    assert result.outcome == "sent"
    assert len(provider.calls) == 1  # no extra LLM call for the lead
    assert "0912" not in json.dumps([m.content for m in provider.calls[0]["messages"]])
    lead = CRSLead.objects.get()
    assert (lead.phone, lead.status, lead.action) == ("0912345678", "sent", "created")
    assert lead.crs_lead_id == "MOCK-0912345678" and lead.source == "Zalo OA"
    assert "Số em 0912 345 678" in lead.transcript and lead.full_name == "Chị Lan"
    assert lead.notify_status == "zalo:ok"  # both channels: CRS and the owner's Zalo
    note = MockChannelProvider.sent[-1]
    assert note[1] == "owner-zalo" and "Lead MỚI" in note[2] and "0912345678" in note[2]
    assert "Công ty: Spa Lan" in note[2]
    assert AuditLog.objects.filter(action="crs.lead_created").exists()

    # Same need again in the next turn: nothing new, no second push.
    again = _say(conversation, "Cảm ơn anh")
    process(again)
    assert CRSLead.objects.count() == 1


def test_existing_phone_updates_note_instead_of_creating(
    process, llm, config, conversation, channel
):
    message = _say(conversation, "Em cần tư vấn AI, số 0912345678")
    llm(lead=LEAD)
    process(message)
    # A day later (outside CRS_LEAD_REPEAT_HOURS) the same phone comes back.
    CRSLead.objects.update(created_at=timezone.now() - datetime.timedelta(hours=25))

    other = ConversationFactory(contact=ContactFactory(channel=channel, display_name="Lan 2"))
    second = _say(other, "Em nhắn lại nè, 0912.345.678, giờ bên em có 5 chi nhánh")
    llm(lead={**LEAD, "scale": "5 chi nhánh"})
    process(second)
    latest = CRSLead.objects.order_by("-id").first()
    assert latest.action == "updated" and latest.crs_lead_id == "MOCK-0912345678"
    assert latest.full_name == "Chị Lan" and latest.scale == "5 chi nhánh"
    assert "Khách CŨ" in MockChannelProvider.sent[-1][2]


def test_no_phone_typed_by_contact_means_no_lead(process, llm, config, conversation):
    _say(conversation, "Số anh 0912345678 nhé", direction="outbound")
    message = _say(conversation, "Em cần tư vấn AI")
    llm(lead=LEAD)
    process(message)
    assert not CRSLead.objects.exists()


@pytest.mark.parametrize("flag", ["global", "tenant"])
def test_off_by_default(process, llm, config, conversation, settings, flag):
    if flag == "global":
        settings.CRS_INTEGRATION_ENABLED = False
    else:
        config.enabled = False
        config.save()
    message = _say(conversation, "Tư vấn giúp em, 0912345678")
    llm(lead=LEAD)
    assert process(message).outcome == "sent"
    # Nothing goes to a CRS, but the number is still listed in the app (anh Sơn, 31/12/2026).
    lead = CRSLead.objects.get()
    assert lead.status == "saved" and lead.attempts == 0 and lead.sent_at is None
    assert lead.notify_status.startswith("zalo:off")


def test_capture_failure_never_breaks_the_reply(process, llm, config, conversation, monkeypatch):
    def boom(*args):
        raise RuntimeError("crs down")

    monkeypatch.setattr(services, "capture_lead", boom)
    message = _say(conversation, "Tư vấn giúp em, 0912345678")
    llm(lead=LEAD)
    assert process(message).outcome == "sent"


def test_test_mode_holds_real_leads(process, llm, config, conversation):
    config.test_mode = True
    config.save()
    message = _say(conversation, "Tư vấn giúp em, 0912345678")
    llm(lead=LEAD)
    process(message)
    lead = CRSLead.objects.get()
    assert lead.status == "held" and lead.last_error.startswith("test_mode")
    assert "chế độ thử" in MockChannelProvider.sent[-1][2]  # owner still told on Zalo


def test_leads_are_tenant_scoped(process, llm, config, conversation, tenant_b):
    """A phone known in tenant A is a NEW lead in tenant B (no cross-tenant dedupe or leak)."""
    message = _say(conversation, "Tư vấn giúp em, 0912345678")
    llm(lead=LEAD)
    process(message)

    channel_b = ChannelFactory(tenant=tenant_b, status="active", mode="auto")
    CRSSettings.objects.create(tenant=tenant_b, enabled=True, test_mode=False)
    conv_b = ConversationFactory(contact=ContactFactory(channel=channel_b))
    UserFactory(tenant=tenant_b, role="owner", email="b@example.com")
    message_b = _say(conv_b, "Tư vấn giúp em, 0912345678")
    process(message_b)
    lead_b = CRSLead.objects.for_tenant(tenant_b).get()
    assert lead_b.action == "created"
    assert CRSLead.objects.for_tenant(tenant_b).count() == 1
    # No Zalo notification configured in B: the owner gets an email instead.
    assert lead_b.notify_status.startswith("zalo:not_configured | email:ok")
    assert mail.outbox[-1].to == ["b@example.com"]


# --- webhook adapter ---------------------------------------------------------------------


def _lead(tenant, **kw):
    return CRSLead.objects.create(
        tenant=tenant,
        phone="0900000001",
        full_name="Khách",
        source="Zalo OA",
        captured_at=timezone.now(),
        data_origin="demo",
        **kw,
    )


def test_webhook_signs_and_creates_then_updates(tenant_a):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"id": "CRS-77"})

    config = CRSSettings.objects.create(
        tenant=tenant_a,
        enabled=True,
        adapter="webhook",
        webhook_url="https://crs.example/hook",
        webhook_secret="s3cret",
    )
    adapter = WebhookAdapter(config, transport=httpx.MockTransport(handler))
    assert adapter.find_by_phone("0900000001") is None
    lead = _lead(tenant_a)
    assert adapter.create_lead(lead) == "CRS-77"
    adapter.add_note("CRS-77", lead)
    body = json.loads(seen[0].content)
    assert body["event"] == "lead.create" and json.loads(seen[1].content)["event"] == "lead.update"
    assert seen[0].headers["X-ZaloAI-Signature"].startswith("sha256=")
    assert config.webhook_secret == CRSSettings.objects.get().webhook_secret  # round-trips


@pytest.mark.parametrize("status,retry", [(500, True), (429, True), (400, False)])
def test_webhook_errors(tenant_a, status, retry):
    config = CRSSettings(tenant=tenant_a, adapter="webhook", webhook_url="https://crs.example/h")
    adapter = WebhookAdapter(
        config, transport=httpx.MockTransport(lambda r: httpx.Response(status, text="no"))
    )
    with pytest.raises(CRSError) as err:
        adapter.create_lead(_lead(tenant_a))
    assert err.value.retry is retry


def test_push_retries_then_fails_and_tells_owner(tenant_a, monkeypatch):
    CRSSettings.objects.create(
        tenant=tenant_a, enabled=True, adapter="webhook", webhook_url="https://crs.example/h"
    )
    UserFactory(tenant=tenant_a, role="owner", email="a@example.com")

    def down(self, phone):
        raise CRSError("network: down")

    monkeypatch.setattr(WebhookAdapter, "find_by_phone", down)
    monkeypatch.setattr(services, "_enqueue", lambda lead_id, countdown=0: None)
    lead = _lead(tenant_a)
    for _ in range(services.MAX_ATTEMPTS):
        lead = services.push_lead(lead.pk)
    assert lead.status == "failed" and lead.attempts == services.MAX_ATTEMPTS
    assert "CHƯA vào được CRS" in mail.outbox[-1].body
    assert lead.last_error == "network: down"


def test_demo_lead_never_goes_to_a_live_crs(tenant_a):
    CRSSettings.objects.create(
        tenant=tenant_a, enabled=True, test_mode=False, adapter="webhook", webhook_url="https://x.y"
    )
    lead = services.push_lead(_lead(tenant_a).pk)
    assert lead.status == "held" and lead.last_error == "demo_lead_in_live_crs"


@override_settings(CRS_INTEGRATION_ENABLED=True)
def test_sample_lead_command_creates_then_updates(tenant_a, capsys):
    CRSSettings.objects.create(tenant=tenant_a, enabled=True)
    call_command("crs_sample_lead", "--tenant", str(tenant_a.pk))
    call_command("crs_sample_lead", "--tenant", tenant_a.slug)
    out = capsys.readouterr().out
    assert "action=created" in out and "action=updated" in out
    assert "Lĩnh vực: Spa, làm đẹp" in out


# --- aitangtoc.com CRS (external-leads API) ---------------------------------------------


@pytest.fixture
def crs_api(settings):
    settings.CRS_EXTERNAL_LEADS_URL = "https://crs.example/api/public/external-leads"
    settings.CRS_EXTERNAL_LEADS_KEY = "test-key"
    seen = []

    def make(status=201, body=None):
        def handler(request):
            seen.append(request)
            return httpx.Response(status, json=body or {"ok": True, "lead_id": "L1"})

        return httpx.MockTransport(handler)

    make.seen = seen
    return make


def test_external_leads_body_matches_crs_contract(tenant_a, crs_api):
    config = CRSSettings(tenant=tenant_a, adapter="external_leads")
    lead = _lead(
        tenant_a,
        company="Spa Lan",
        need_group="Đào tạo AI",
        problem="Muốn AI trả lời khách",
        summary="Spa muốn AI",
        call_now=True,
        transcript="[06/12 19:30] Lan: tư vấn giúp em",
    )
    adapter = ExternalLeadsAdapter(config, transport=crs_api())
    assert adapter.create_lead(lead) == "L1"
    request = crs_api.seen[0]
    assert request.headers["x-api-key"] == "test-key"
    assert request.headers["authorization"] == "Bearer test-key"
    body = json.loads(request.content)
    assert body["source"] == "zalo" and body["level"] == "lead_nong"
    assert body["utm_campaign"] == "Zalo OA" and body["segment"] == "unknown"
    assert body["external_id"] == f"zalo-ai-lead-{lead.pk}" and body["name"] == "Khách"
    assert "Đoạn chat gốc" in body["problem"] and "role" not in body  # empty fields left out
    assert body["consent_at"].startswith(str(lead.captured_at.year))
    lead.call_now = False
    lead.need_group = "x" * 60
    lead.transcript = "y" * 5000
    body = adapter.body(lead)
    assert body["level"] == "lead_moi" and len(body["need_group"]) == 40
    assert len(body["problem"]) == 2000


@pytest.mark.parametrize(
    "status,retry,after", [(500, True, None), (429, True, 600), (401, False, None)]
)
def test_external_leads_errors(tenant_a, crs_api, status, retry, after):
    adapter = ExternalLeadsAdapter(
        CRSSettings(tenant=tenant_a, adapter="external_leads"),
        transport=crs_api(status, {"error": "x"}),
    )
    with pytest.raises(CRSError) as err:
        adapter.create_lead(_lead(tenant_a))
    assert (err.value.retry, err.value.retry_after) == (retry, after)


def test_external_leads_needs_key(tenant_a, settings):
    settings.CRS_EXTERNAL_LEADS_KEY = ""
    with pytest.raises(CRSError) as err:
        ExternalLeadsAdapter(CRSSettings(tenant=tenant_a)).create_lead(_lead(tenant_a))
    assert err.value.retry is False


def test_external_leads_ok_false_is_refused(tenant_a, crs_api):
    adapter = ExternalLeadsAdapter(
        CRSSettings(tenant=tenant_a), transport=crs_api(200, {"ok": False, "fields": ["phone"]})
    )
    with pytest.raises(CRSError):
        adapter.create_lead(_lead(tenant_a))


def test_external_leads_update_posts_again(tenant_a, crs_api):
    adapter = ExternalLeadsAdapter(CRSSettings(tenant=tenant_a), transport=crs_api())
    assert adapter.add_note("L1", _lead(tenant_a)) == "L1"
    assert len(crs_api.seen) == 1


def test_mock_pushes_do_not_count_as_known_in_the_real_crs(tenant_a, crs_api, monkeypatch):
    """A sample lead sent to the mock first must still be created in the real CRS."""
    config = CRSSettings.objects.create(tenant=tenant_a, enabled=True)
    monkeypatch.setattr(services, "notify_owner", lambda lead, config: "")
    services.push_lead(_lead(tenant_a).pk)  # mock
    config.adapter = "external_leads"
    config.save()
    transport = crs_api(201, {"ok": True, "lead_id": "REAL-1"})
    monkeypatch.setattr(
        services, "get_adapter", lambda c, lead=None: ExternalLeadsAdapter(c, transport=transport)
    )
    real = services.push_lead(_lead(tenant_a).pk)
    assert (real.action, real.crs_lead_id) == ("created", "REAL-1")
    again = services.push_lead(_lead(tenant_a).pk)
    assert (again.action, again.crs_lead_id) == ("updated", "REAL-1")


def test_notify_owner_main_account_on_personal_channel(tenant_a, monkeypatch):
    """Personal Zalo: owner notice first; a contact id falls back to the normal send."""
    from apps.channels.providers.base import SendResult

    calls = []

    class Provider:
        def send_owner_notice(self, recipient, text, configured=False):
            assert configured
            calls.append(("notice", recipient, text))
            if recipient != "main-1":
                return SendResult(ok=False, error="not_owner_account")
            return SendResult(ok=True)

        def send_text(self, recipient, text):
            calls.append(("text", recipient, text))
            return SendResult(ok=False, error="guard:no_inbound")

    monkeypatch.setattr("apps.channels.providers.get_provider", lambda channel: Provider())
    channel = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal")
    config = CRSSettings.objects.create(
        tenant=tenant_a, enabled=True, notify_channel=channel, notify_zalo_user_id="main-1"
    )
    assert services.notify_owner(_lead(tenant_a), config) == "zalo:ok"
    assert calls[-1][:2] == ("notice", "main-1") and "0900000001" in calls[-1][2]
    config.notify_zalo_user_id = "contact-9"
    config.notify_email = False
    assert services.notify_owner(_lead(tenant_a), config) == "zalo:failed:guard:no_inbound"
    assert calls[-1][:2] == ("text", "contact-9")


def test_notice_echo_does_not_pause_the_ai(tenant_a, monkeypatch, settings):
    """06/12: the Zalo echo of a lead notice read as 'owner typed' and paused the AI."""
    from apps.channels.providers.base import ChannelEvent, InboundMessage, SendResult
    from apps.conversations.inbound import _store_message

    settings.HUMAN_TAKEOVER_AUTO_MINUTES = 30

    class Provider:
        def send_owner_notice(self, recipient, text, configured=False):
            return SendResult(ok=True, message_id="zmsg-1")

    monkeypatch.setattr("apps.channels.providers.get_provider", lambda channel: Provider())
    channel = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal")
    owner = ContactFactory(channel=channel, zalo_user_id="owner-seen")
    conversation = ConversationFactory(contact=owner)
    config = CRSSettings.objects.create(
        tenant=tenant_a, enabled=True, notify_channel=channel, notify_zalo_user_id="owner-seen"
    )
    assert services.notify_owner(_lead(tenant_a), config) == "zalo:ok"
    stored = conversation.messages.get(zalo_message_id="zmsg-1")
    assert stored.direction == "outbound" and stored.is_ai_generated
    echo = ChannelEvent(
        kind="message",
        event_name="message",
        dedupe_key="zmsg-1",
        user_id="owner-seen",
        message=InboundMessage(sender_id="owner-seen", text=stored.content, message_id="zmsg-1"),
        outbound=True,
    )
    assert _store_message(channel, echo) is False
    conversation.refresh_from_db()
    assert not conversation.human_takeover
    # A second notice with an id the echo already stored is not duplicated.
    services._record_notice(channel, "owner-seen", "x", SendResult(ok=True, message_id="zmsg-1"))
    assert conversation.messages.filter(zalo_message_id="zmsg-1").count() == 1
    services._record_notice(channel, "nobody", "x", SendResult(ok=True, message_id="z2"))


# --- 07/12/2026: "AI - Trợ lý Thầy Sơn" stayed silent on a lead ---------------------------

CONSULTANT = "AI - Trợ lý Thầy Sơn"


@pytest.fixture
def consultant(channel):
    channel.config = {
        **(channel.config or {}),
        "speak_as": "consultant",
        "assistant_name": CONSULTANT,
    }
    channel.save()
    return channel


def test_consultant_self_intro_is_sent_not_held(process, llm, config, consultant, conversation):
    """Before: 'Tôi là AI - Trợ lý Thầy Sơn' tripped the ai_meta filter -> waited for approval."""
    message = _say(conversation, "Số điện thoại của Cô ấy là 0999888999.")
    llm(
        reply=f"Dạ, Tôi là {CONSULTANT}, tôi đã nhận số của cô ấy và chuyển Thầy Sơn ạ.",
        confidence=0.9,
        needs_human=False,
        lead={**LEAD, "call_now": False},
    )
    result = process(message)
    assert "output:ai_meta" not in result.reasons
    assert result.outcome == "sent"
    assert CRSLead.objects.filter(phone="0999888999").exists()


def test_consultant_call_back_request_is_answered_when_lead_reaches_owner(
    process, llm, config, consultant, conversation
):
    _say(conversation, "Số điện thoại của Cô ấy là 0999888999.")
    message = _say(conversation, "Gọi sớm cho khách nhé")
    llm(
        reply="Dạ tôi đã chuyển thông tin cho Thầy Sơn, Thầy sẽ gọi lại sớm ạ.",
        confidence=0.9,
        needs_human=True,
        handoff_reason="urgent",
        lead={**LEAD, "call_now": True},
    )
    result = process(message)
    assert "lead_handoff:urgent" in result.reasons
    assert result.outcome == "sent"


@pytest.mark.parametrize("case", ["owner_channel", "no_phone", "crs_off", "upset", "no_lead"])
def test_call_back_still_handed_over_otherwise(
    process, llm, config, channel, conversation, settings, case
):
    if case != "owner_channel":
        channel.config = {"speak_as": "consultant", "assistant_name": CONSULTANT}
        channel.save()
    if case == "crs_off":
        settings.CRS_INTEGRATION_ENABLED = False
    if case != "no_phone":
        _say(conversation, "Số của cô ấy 0999888999")
    message = _say(conversation, "Gọi sớm cho khách nhé")
    llm(
        reply="Dạ tôi đã chuyển Thầy Sơn ạ.",
        confidence=0.9,
        needs_human=True,
        handoff_reason="upset" if case == "upset" else "urgent",
        lead=None if case == "no_lead" else {**LEAD, "call_now": True},
    )
    result = process(message)
    assert result.outcome == "escalated"
    assert not any(r.startswith("lead_handoff") for r in result.reasons)


def test_consultant_prompt_explains_call_back_only_with_crs(tenant_a, config, consultant, settings):
    rule = "this is answered, not handed over"
    assert rule in build_stable_prompt(tenant_a, consultant)
    settings.CRS_INTEGRATION_ENABLED = False
    assert rule not in build_stable_prompt(tenant_a, consultant)


def test_same_lead_reworded_is_pushed_and_announced_once(
    process, llm, config, conversation, channel
):
    """07/12/2026: 3 messages -> 3 CRS pushes (3 CRS e-mails) + 3 "Khách CŨ" notices."""
    from apps.integrations.crs import adapters

    pushes = []
    real = adapters.MockAdapter.create_lead

    def spy(self, lead):
        pushes.append(lead.pk)
        return real(self, lead)

    adapters.MockAdapter.create_lead = spy
    try:
        _say(conversation, "Số điện thoại của Cô ấy là 0999888999.")
        first = _say(conversation, "Giáo viên trường Nguyễn Tất Thành")
        llm(lead={**LEAD, "summary": "Trường cần đào tạo AI", "scale": ""})
        process(first)
        sent_before = len(MockChannelProvider.sent)
        for text, summary in [
            ("Gọi sớm cho khách nhé", "Trường cần đào tạo AI, gọi sớm"),
            ("Họ đang rất cần đấy", "Cô Hoa cần đào tạo AI gấp cho 100 giáo viên"),
        ]:
            llm(lead={**LEAD, "summary": summary, "scale": "100 giáo viên", "call_now": True})
            process(_say(conversation, text))
    finally:
        adapters.MockAdapter.create_lead = real
    lead = CRSLead.objects.get()  # one record, one push
    assert len(pushes) == 1
    # Only the AI replies went out afterwards, no second owner notice.
    notices = [m for m in MockChannelProvider.sent[sent_before:] if m[1] == "owner-zalo"]
    assert notices == []
    assert lead.call_now and lead.scale == "100 giáo viên"
    assert lead.summary == "Cô Hoa cần đào tạo AI gấp cho 100 giáo viên"
    assert AuditLog.objects.filter(action="crs.lead_merged").exists()


def test_source_label_follows_channel_type(tenant_a, config, channel):
    assert services.source_label(config, channel) == channel.get_channel_type_display()
    personal = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal")
    assert services.source_label(config, personal) == "Zalo cá nhân"
    config.source_label = "Zalo Thầy Sơn"
    assert services.source_label(config, personal) == "Zalo Thầy Sơn"
