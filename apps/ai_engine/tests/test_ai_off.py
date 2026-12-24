"""Tắt AI theo kênh (anh Sơn 24/12/2026): on the owner's own account the AI does nothing at all,
and the owner switches it back on when needed. Other channels keep working."""

import pytest

from apps.ai_engine import pipeline
from apps.ai_engine.models import AIReplyLog
from apps.channels.models import Channel
from apps.channels.providers.mock import MockChannelProvider
from apps.conversations.models import Message, PendingOwnerSend
from apps.permissions.models import ApprovalQueue
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory

pytestmark = pytest.mark.django_db


def _set_mode(channel, mode):
    Channel.objects.filter(pk=channel.pk).update(mode=mode)


def _nothing_happened():
    return not (
        MockChannelProvider.sent
        or PendingOwnerSend.objects.exists()
        or ApprovalQueue.objects.exists()
        or Message.objects.filter(direction="outbound").exists()
    )


def test_off_channel_neither_replies_nor_drafts(llm, channel, inbound):
    _set_mode(channel, "off")
    run = pipeline.process_inbound_message(inbound("Cần gấp, muốn mua ngay").pk)
    assert run.outcome == AIReplyLog.Outcome.SKIPPED and run.reasons == ["channel_ai_off"]
    assert llm.main.calls == [], "no model call: an AI that is off costs nothing"
    assert _nothing_happened()
    run.conversation.refresh_from_db()
    assert run.conversation.is_hot_lead is False


def test_off_channel_does_not_silence_the_other_channels(llm, tenant_a, channel, inbound):
    """Two assistants work while the owner's own account is off."""
    _set_mode(channel, "off")
    pipeline.process_inbound_message(inbound().pk)
    for _ in range(2):
        other = ChannelFactory(tenant=tenant_a, status="active", mode="auto")
        contact = ContactFactory(channel=other, reply_permission="auto_reply")
        message = MessageFactory(conversation=ConversationFactory(contact=contact), content="Chào")
        run = pipeline.process_inbound_message(message.pk)
        assert run.outcome == AIReplyLog.Outcome.SENT
    assert len(MockChannelProvider.sent) == 2


def test_switching_on_answers_new_messages_only(llm, channel, inbound):
    _set_mode(channel, "off")
    old = pipeline.process_inbound_message(inbound("Tin lúc đang tắt").pk)
    _set_mode(channel, "auto")
    new = pipeline.process_inbound_message(inbound("Tin sau khi bật").pk)
    old.refresh_from_db()
    assert old.outcome == AIReplyLog.Outcome.SKIPPED
    assert new.outcome == AIReplyLog.Outcome.SENT and len(MockChannelProvider.sent) == 1


def test_switched_off_while_the_model_is_thinking_keeps_no_draft(
    llm, channel, inbound, monkeypatch
):
    # needs_human would otherwise leave a draft in the approval queue.
    llm.reply("Để em hỏi lại ạ", needs_human=True)
    real = pipeline.generate_draft

    def slow(*args, **kwargs):
        drafted = real(*args, **kwargs)
        _set_mode(channel, "off")
        return drafted

    monkeypatch.setattr(pipeline, "generate_draft", slow)
    run = pipeline.process_inbound_message(inbound().pk)
    assert run.outcome == AIReplyLog.Outcome.SKIPPED and "late:channel_ai_off" in run.reasons
    assert _nothing_happened()


def test_switched_off_while_the_model_fails_sends_no_fallback(llm, channel, inbound, monkeypatch):
    from apps.ai_engine.llm import LLMError

    def broken(*args, **kwargs):
        _set_mode(channel, "off")
        raise LLMError("down")

    monkeypatch.setattr(pipeline, "generate_draft", broken)
    run = pipeline.process_inbound_message(inbound().pk)
    assert run.outcome == AIReplyLog.Outcome.SKIPPED
    assert _nothing_happened()


def test_a_reply_waiting_to_go_out_is_dropped(llm, channel, conversation, inbound):
    message = inbound()
    run = AIReplyLog.objects.create(
        tenant=conversation.tenant,
        conversation=conversation,
        inbound_message=message,
        outcome=AIReplyLog.Outcome.RETRY_SCHEDULED,
        decision="auto_reply",
        draft="Dạ em chào anh",
    )
    _set_mode(channel, "off")
    run = AIReplyLog.objects.get(pk=run.pk)
    assert pipeline.show_typing_for(run) is False
    assert pipeline.send_auto_reply(run, delayed=True).outcome == AIReplyLog.Outcome.SKIPPED
    assert _nothing_happened()


def test_a_person_can_still_send_from_the_app(client_a, channel, conversation, inbound):
    inbound()
    _set_mode(channel, "off")
    response = client_a.post(
        f"/api/conversations/{conversation.pk}/reply/", {"text": "Anh đây"}, format="json"
    )
    assert response.status_code == 201, response.content
    assert len(MockChannelProvider.sent) == 1
