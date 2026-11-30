"""Owner features first built on the trial machine (27/11, Quy chế Zalo AI v3), upstreamed so
the repository matches the version that already runs there: hot leads, learning from the
owner's edits, and the "typing..." indicator on personal channels."""

import pytest

from apps.ai_engine import pipeline, safety
from apps.ai_engine.learning import MAX_SAMPLES, record_owner_edit
from apps.ai_engine.models import AIReplyLog, CommunicationStyle
from common.models import AuditLog
from tests.factories import ApprovalFactory, MessageFactory

pytestmark = pytest.mark.django_db


def test_hot_lead_keyword():
    assert safety.hot_lead_keyword("Em cần ngay trong tuần") == "can ngay"
    assert safety.hot_lead_keyword("Chào anh") is None
    assert safety.hot_lead_keyword("") is None


def test_hot_lead_is_flagged_once_and_shown_on_approvals(llm, inbound, conversation, client_a):
    conversation.contact.reply_permission = "need_approval"
    conversation.contact.save()
    pipeline.process_inbound_message(inbound("Em muốn đặt gấp 2 suất").pk)
    conversation.refresh_from_db()
    assert conversation.is_hot_lead and conversation.hot_lead_keyword
    assert conversation.hot_lead_at is not None
    first_keyword = conversation.hot_lead_keyword
    pipeline.process_inbound_message(inbound("Chốt đơn luôn nhé").pk)
    conversation.refresh_from_db()
    assert conversation.hot_lead_keyword == first_keyword  # flagged once
    assert AuditLog.objects.filter(action="lead.hot_detected").count() == 1
    item = client_a.get("/api/approvals/").json()["results"][0]
    assert item["is_hot_lead"] is True and item["hot_lead_keyword"] == first_keyword


def test_ordinary_message_is_not_a_hot_lead(llm, inbound, conversation):
    pipeline.process_inbound_message(inbound("Chào anh").pk)
    conversation.refresh_from_db()
    assert not conversation.is_hot_lead


def test_record_owner_edit(tenant_a):
    record_owner_edit(tenant_a, "Dạ", "Dạ")  # unchanged: nothing to learn
    record_owner_edit(tenant_a, "Dạ", "  ")
    assert not CommunicationStyle.objects.filter(tenant=tenant_a).exists()
    record_owner_edit(tenant_a, "Dạ em chào anh", "Chào anh nhé")
    record_owner_edit(tenant_a, "", "Anh gọi lại sau")
    style = CommunicationStyle.objects.get(tenant=tenant_a)
    assert style.sample_messages[0].startswith("Chủ tự viết")
    assert "Chào anh nhé" in style.sample_messages[1]
    for i in range(MAX_SAMPLES + 5):
        record_owner_edit(tenant_a, "a", f"b{i}")
    style.refresh_from_db()
    assert len(style.sample_messages) == MAX_SAMPLES


def test_approving_an_edited_draft_teaches_the_style(client_a, tenant_a):
    msg = MessageFactory(conversation__contact__channel__tenant=tenant_a)
    item = ApprovalFactory(message=msg, proposed_response="Dạ em chào anh ạ")
    response = client_a.post(
        f"/api/approvals/{item.pk}/approve/", {"modified_response": "Chào em"}, format="json"
    )
    assert response.status_code == 200
    style = CommunicationStyle.objects.get(tenant=tenant_a)
    assert "Chào em" in style.sample_messages[0]


def test_typing_indicator_never_breaks_the_reply(
    llm, inbound, monkeypatch, django_capture_on_commit_callbacks
):
    from apps.channels.models import Channel

    monkeypatch.setattr(Channel, "is_personal", property(lambda self: True))
    monkeypatch.setattr(pipeline, "_personal_human_delay", lambda text, **kw: 3)
    shown = []

    class Boom:
        def typing(self, channel, thread_id):
            shown.append(thread_id)
            raise RuntimeError("sidecar hiccup")

    # By dotted path: the AI engine must not import the isolated provider directly.
    monkeypatch.setattr(
        "apps.channels.providers.personal_unofficial.adapter.get_adapter", lambda: Boom()
    )
    message = inbound()
    with django_capture_on_commit_callbacks(execute=True):
        pipeline.process_inbound_message(message.pk)
    run = AIReplyLog.objects.get(inbound_message=message)
    assert shown and run.outcome == AIReplyLog.Outcome.SENT
