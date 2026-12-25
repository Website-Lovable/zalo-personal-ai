"""V6.0 GĐ2 – Điều khiển AI: per-tenant AI skills, Thử AI, "Vì sao?", internal notes."""

import pytest

from apps.ai_engine import pipeline, skills
from apps.ai_engine.models import AISkillSetting, AISkillUsage
from apps.contacts.models import Contact
from apps.conversations.models import Conversation, ConversationNote, Message
from conftest import auth_client
from tests.factories import (
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    MessageFactory,
    UserFactory,
    grant_channel,
)

pytestmark = pytest.mark.django_db


# --- skills module -----------------------------------------------------------------------
def test_skill_defaults_on_and_unlimited(tenant_a, settings):
    settings.AI_WEB_SEARCH_ENABLED = True
    assert skills.allowed(tenant_a, skills.WEB_SEARCH)
    assert skills.remaining(tenant_a, skills.WEB_SEARCH) is None


def test_env_ceiling_wins_over_tenant_switch(tenant_a, settings):
    settings.AI_WEB_SEARCH_ENABLED = False
    skills.update(tenant_a, skills.WEB_SEARCH, enabled=True)
    assert not skills.allowed(tenant_a, skills.WEB_SEARCH)
    row = {r["skill"]: r for r in skills.overview(tenant_a)}[skills.WEB_SEARCH]
    assert row["state"] == "system_off" and row["note"]


def test_lower_of_tenant_and_operator_cap_applies(tenant_a, settings):
    settings.AI_VISION_ENABLED = True
    skills.update(tenant_a, skills.VISION, monthly_limit=10, operator_cap=3)
    skills.record_use(tenant_a, skills.VISION, 2)
    assert skills.remaining(tenant_a, skills.VISION) == 1
    skills.record_use(tenant_a, skills.VISION)
    assert not skills.allowed(tenant_a, skills.VISION)
    row = {r["skill"]: r for r in skills.overview(tenant_a)}[skills.VISION]
    assert row["state"] == "limit_reached"
    assert row["used_this_month"] == 3 and row["cost_this_month_vnd"] == 3 * 120


def test_operator_block_and_tenant_switch(tenant_a, settings):
    settings.AI_VISION_ENABLED = True
    skills.update(tenant_a, skills.VISION, enabled=False)
    assert not skills.allowed(tenant_a, skills.VISION)
    skills.update(tenant_a, skills.VISION, enabled=True, operator_disabled=True)
    assert not skills.allowed(tenant_a, skills.VISION)
    assert not skills.switched_on(tenant_a, skills.VISION)


def test_usage_is_per_tenant(tenant_a, tenant_b):
    skills.record_use(tenant_a, skills.DESIGN, 4)
    skills.record_use(tenant_a, skills.DESIGN)
    assert skills.used(tenant_a, skills.DESIGN) == 5
    assert skills.used(tenant_b, skills.DESIGN) == 0
    assert AISkillUsage.objects.count() == 1


def test_design_off_for_tenant_stops_images(tenant_a, settings):
    from apps.design import services as design

    settings.AI_IMAGE_ENABLED = True
    channel = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal", status="active")
    conversation = ConversationFactory(contact=ContactFactory(channel=channel))
    assert design.enabled_for(conversation)
    skills.update(tenant_a, skills.DESIGN, enabled=False)
    assert not design.enabled_for(conversation)


def test_web_search_section_follows_tenant_switch(tenant_a, settings):
    from apps.ai_engine.prompt import _skill_on

    settings.AI_WEB_SEARCH_ENABLED = True
    assert _skill_on(tenant_a, "web_search")
    skills.update(tenant_a, skills.WEB_SEARCH, enabled=False)
    assert not _skill_on(tenant_a, "web_search")


def test_voice_limit_caps_transcription(tenant_a, settings, monkeypatch):
    from apps.ai_engine import speech

    settings.STT_ENABLED = True
    settings.STT_BACKEND = "mock"
    calls = []
    monkeypatch.setattr(speech, "transcribe_message", lambda m: calls.append(m.pk) or True)
    conversation = ConversationFactory(
        contact=ContactFactory(channel=ChannelFactory(tenant=tenant_a))
    )
    for _ in range(3):
        MessageFactory(conversation=conversation, message_type="audio", content="[voice]")
    skills.update(tenant_a, skills.VOICE, monthly_limit=2)
    assert speech.transcribe_pending(conversation) == 2
    assert skills.used(tenant_a, skills.VOICE) == 2
    assert speech.transcribe_pending(conversation) == 0


# --- /api/ai/skills/ -------------------------------------------------------------------
def test_skills_api_lists_and_updates(client_a, client_b, owner_a, tenant_a):
    data = client_a.get("/api/ai/skills/").json()
    assert {r["skill"] for r in data["results"]} == {s.key for s in skills.CATALOGUE}
    res = client_a.patch(
        "/api/ai/skills/", {"skill": "music", "enabled": False, "monthly_limit": 5}, format="json"
    )
    assert res.status_code == 200
    row = {r["skill"]: r for r in res.json()["results"]}["music"]
    assert row["enabled"] is False and row["monthly_limit"] == 5
    # The other tenant does not see it.
    other = {r["skill"]: r for r in client_b.get("/api/ai/skills/").json()["results"]}
    assert other["music"]["enabled"] is True and other["music"]["monthly_limit"] is None


def test_skills_api_needs_owner_to_write(tenant_a, admin_a, viewer_a):
    body = {"skill": "music", "enabled": False}
    assert auth_client(viewer_a).get("/api/ai/skills/").status_code == 200
    assert auth_client(admin_a).patch("/api/ai/skills/", body, format="json").status_code == 403


def test_tenant_cannot_exceed_operator_cap_or_unblock(client_a, tenant_a):
    skills.update(tenant_a, skills.WEB_SEARCH, operator_cap=50)
    res = client_a.patch(
        "/api/ai/skills/", {"skill": "web_search", "monthly_limit": 80}, format="json"
    )
    assert res.status_code == 400
    skills.update(tenant_a, skills.WEB_SEARCH, operator_disabled=True)
    res = client_a.patch("/api/ai/skills/", {"skill": "web_search", "enabled": True}, format="json")
    assert res.status_code == 400


def test_operator_skills_api_staff_only(client_a, tenant_a, tenant_b):
    url = f"/api/operator/tenants/{tenant_b.pk}/skills/"
    assert client_a.get(url).status_code == 403
    staff = UserFactory(tenant=tenant_a, role="owner", is_staff=True)
    client = auth_client(staff)
    res = client.patch(
        url, {"skill": "video", "operator_cap": 7, "operator_disabled": True}, format="json"
    )
    assert res.status_code == 200
    setting = AISkillSetting.objects.get(tenant=tenant_b, skill="video")
    assert setting.operator_cap == 7 and setting.operator_disabled
    assert not AISkillSetting.objects.filter(tenant=tenant_a).exists()
    assert client.get(url).json()["tenant"]["id"] == tenant_b.pk


# --- Thử AI ----------------------------------------------------------------------------
def test_preview_text_stores_nothing(client_a, tenant_a, llm):
    channel = ChannelFactory(tenant=tenant_a, status="active")
    before = (Contact.objects.count(), Conversation.objects.count(), Message.objects.count())
    res = client_a.post(
        "/api/ai/preview/",
        {"text": "Bên em có khóa học AI không?", "relationship": "customer"},
        format="json",
    )
    assert res.status_code == 200, res.content
    data = res.json()
    assert data["draft"] and data["decision_label"] and isinstance(data["reasons_text"], list)
    after = (Contact.objects.count(), Conversation.objects.count(), Message.objects.count())
    assert before == after
    assert channel.pk  # used as the default channel


def test_preview_text_shows_draft_even_when_stopped(client_a, tenant_a, llm):
    from apps.ai_engine.models import AIControl

    ChannelFactory(tenant=tenant_a, status="active")
    AIControl.objects.update_or_create(tenant=tenant_a, defaults={"emergency_stop": True})
    data = client_a.post("/api/ai/preview/", {"text": "Chào em"}, format="json").json()
    assert data["skip"] is True and data["draft"]
    assert any("Dừng khẩn cấp" in r for r in data["reasons_text"])


def test_preview_text_needs_a_channel_of_this_tenant(client_a, tenant_b, llm):
    assert client_a.post("/api/ai/preview/", {"text": "Chào"}, format="json").status_code == 400
    other = ChannelFactory(tenant=tenant_b)
    res = client_a.post("/api/ai/preview/", {"text": "Chào", "channel": other.pk}, format="json")
    assert res.status_code == 404


def test_preview_needs_text_or_conversation(client_a):
    assert client_a.post("/api/ai/preview/", {}, format="json").status_code == 400


# --- Vì sao? ---------------------------------------------------------------------------
def test_why_explains_a_sent_message(client_a, client_b, tenant_a, llm):
    channel = ChannelFactory(tenant=tenant_a, status="active", mode="auto")
    contact = ContactFactory(channel=channel, reply_permission="auto_reply")
    conversation = ConversationFactory(contact=contact)
    message = MessageFactory(conversation=conversation, content="Chào anh")
    run = pipeline.process_inbound_message(message.pk)
    assert run.output_message_id
    res = client_a.get(f"/api/ai/runs/why/?message={run.output_message_id}")
    assert res.status_code == 200
    data = res.json()
    assert data["outcome_label"] == "Đã tự gửi" and data["reasons_text"]
    assert client_b.get(f"/api/ai/runs/why/?message={run.output_message_id}").status_code == 404
    assert client_a.get("/api/ai/runs/why/?message=x").status_code == 400


def test_reason_codes_read_as_vietnamese():
    from apps.ai_engine.explain import reasons_text

    assert reasons_text(["sensitive:gia", "emergency_stop", "new_code"]) == [
        "Có nội dung nhạy cảm (giá), cần bạn duyệt.",
        "Đang bật Dừng khẩn cấp, AI không trả lời ai.",
        "new_code",
    ]


# --- internal notes --------------------------------------------------------------------
def _conv(tenant):
    return ConversationFactory(contact=ContactFactory(channel=ChannelFactory(tenant=tenant)))


def test_notes_add_list_delete(client_a, owner_a, tenant_a):
    conversation = _conv(tenant_a)
    url = f"/api/conversations/{conversation.pk}/notes/"
    res = client_a.post(url, {"body": "  Khách hẹn gọi lại thứ 2  "}, format="json")
    assert res.status_code == 201
    assert res.json()["body"] == "Khách hẹn gọi lại thứ 2"
    listed = client_a.get(url).json()["results"]
    assert len(listed) == 1 and listed[0]["author_name"]
    assert client_a.post(url, {"body": "   "}, format="json").status_code == 400
    note_id = listed[0]["id"]
    assert client_a.delete(f"{url}{note_id}/").status_code == 204
    assert not ConversationNote.objects.exists()


def test_notes_are_tenant_isolated(client_a, client_b, tenant_a):
    conversation = _conv(tenant_a)
    note = ConversationNote.objects.create(
        tenant=tenant_a, conversation=conversation, body="Bí mật nội bộ"
    )
    url = f"/api/conversations/{conversation.pk}/notes/"
    assert client_b.get(url).status_code == 404
    assert client_b.post(url, {"body": "x"}, format="json").status_code == 404
    assert client_b.delete(f"{url}{note.pk}/").status_code == 404
    assert ConversationNote.objects.filter(pk=note.pk).exists()


def test_notes_roles(tenant_a, viewer_a, owner_a):
    conversation = _conv(tenant_a)
    url = f"/api/conversations/{conversation.pk}/notes/"
    viewer = auth_client(grant_channel(viewer_a, conversation.channel))
    assert viewer.get(url).status_code == 200
    assert viewer.post(url, {"body": "x"}, format="json").status_code == 403
    staff = grant_channel(UserFactory(tenant=tenant_a, role="staff"), conversation.channel)
    note = ConversationNote.objects.create(
        tenant=tenant_a, conversation=conversation, author=owner_a, body="Của chủ"
    )
    assert auth_client(staff).delete(f"{url}{note.pk}/").status_code == 403
    assert auth_client(owner_a).delete(f"{url}{note.pk}/").status_code == 204


def test_notes_never_reach_the_ai_prompt(tenant_a, llm):
    channel = ChannelFactory(tenant=tenant_a, status="active", mode="auto")
    contact = ContactFactory(channel=channel, reply_permission="auto_reply")
    conversation = ConversationFactory(contact=contact)
    ConversationNote.objects.create(tenant=tenant_a, conversation=conversation, body="GHICHU-XYZ")
    message = MessageFactory(conversation=conversation, content="Chào anh")
    pipeline.process_inbound_message(message.pk)
    sent = " ".join(str(c) for c in llm.main.calls)
    assert "GHICHU-XYZ" not in sent
