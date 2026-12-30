"""A contact nobody set follows the channel: "Tự trả lời" really sends (owner, 30/12/2026)."""

from importlib import import_module

import pytest
from django.apps import apps as django_apps

from apps.ai_engine import pipeline
from apps.ai_engine.models import AIReplyLog
from apps.channels.providers.mock import MockChannelProvider
from apps.permissions import checker
from apps.permissions.models import PermissionRule
from tests.factories import ContactFactory, ConversationFactory, MessageFactory

pytestmark = pytest.mark.django_db
Outcome = AIReplyLog.Outcome


def _message(channel, text="Làm cho anh bài thơ mùa thu Hà Nội", **contact_fields):
    contact = ContactFactory(channel=channel, **contact_fields)
    return MessageFactory(conversation=ConversationFactory(contact=contact), content=text)


def _decide(message):
    return checker.check_before_llm(message, message.conversation)


def test_new_contact_on_auto_channel_gets_the_reply_sent(llm, channel):
    message = _message(channel)
    assert message.conversation.contact.reply_permission == "follow_channel"
    run = pipeline.process_inbound_message(message.pk)
    assert run.outcome == Outcome.SENT and "channel_mode" in run.reasons
    assert len(MockChannelProvider.sent) == 1


def test_new_contact_on_assist_channel_still_waits_for_approval(channel):
    channel.mode = "assist"
    channel.save()
    decision = _decide(_message(channel))
    assert decision.action == checker.APPROVAL and decision.reasons == ["channel_mode"]


def test_contact_set_to_need_approval_stays_held(channel):
    decision = _decide(_message(channel, reply_permission="need_approval"))
    assert decision.action == checker.APPROVAL and decision.reasons == ["contact_default"]


def test_rules_groups_and_sensitive_topics_still_come_first(tenant_a, channel):
    grouped = _message(channel)
    group = tenant_a_group(tenant_a, grouped.conversation.contact)
    assert _decide(grouped).action == checker.APPROVAL
    group.delete()
    assert _decide(_message(channel, "Anh giảm giá cho em được không?")).action == checker.APPROVAL
    PermissionRule.objects.create(tenant=tenant_a, name="Giữ hết", action="need_approval")
    assert _decide(_message(channel)).action == checker.APPROVAL


def tenant_a_group(tenant, contact):
    from apps.contacts.models import ContactGroup

    group = ContactGroup.objects.create(tenant=tenant, name="VIP")
    group.contacts.add(contact)
    return group


def test_migration_keeps_only_the_choices_a_person_saved(client_a, channel):
    chosen = ContactFactory(channel=channel, reply_permission="need_approval")
    untouched = ContactFactory(channel=channel, reply_permission="need_approval")
    silent = ContactFactory(channel=channel, reply_permission="do_not_reply")
    response = client_a.patch(
        f"/api/contacts/{chosen.pk}/", {"reply_permission": "need_approval"}, "json"
    )
    assert response.status_code == 200
    migration = import_module("apps.contacts.migrations.0003_contact_follow_channel")
    migration.forwards(django_apps, None)
    for contact in (chosen, untouched, silent):
        contact.refresh_from_db()
    assert chosen.reply_permission == "need_approval"
    assert untouched.reply_permission == "follow_channel"
    assert silent.reply_permission == "do_not_reply"


def test_a_group_cannot_follow_the_channel(client_a):
    response = client_a.post(
        "/api/contact-groups/", {"name": "X", "default_permission": "follow_channel"}, "json"
    )
    assert response.status_code == 400
