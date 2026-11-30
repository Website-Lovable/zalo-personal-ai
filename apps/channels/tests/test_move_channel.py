"""A channel connected under the wrong tenant is handed over with everything it owns.

Regression for 30/11: a staff member's personal Zalo was connected inside the owner's tenant,
so her customers' messages showed up for the owner and the AI answered with his persona.
"""

from datetime import timedelta

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import ChannelMember
from apps.channels.models import Channel, ChannelRiskAcknowledgement
from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
from apps.channels.services import move_channel_to_tenant
from apps.contacts.models import Contact
from apps.conversations.models import Conversation, Message
from apps.memory.models import LongTermMemory, ShortTermMemory
from apps.permissions.models import ApprovalQueue
from common.models import AuditLog
from tests.factories import (
    ApprovalFactory,
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    LongTermMemoryFactory,
    MessageFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _reset_fake():
    FakePersonalAdapter.reset()
    yield
    FakePersonalAdapter.reset()


@pytest.fixture
def wrong_tenant_channel(tenant_a, owner_a, admin_a):
    channel = ChannelFactory(
        tenant=tenant_a,
        channel_type="zalo_personal",
        name="Zalo của cô Quyên",
        status=Channel.Status.ACTIVE,
        session_data="fake-session",
        config={"zalo_account_id": "acc-quyen", "logged_in_by": owner_a.pk},
    )
    ChannelRiskAcknowledgement.objects.create(
        tenant=tenant_a,
        channel=channel,
        acknowledged_by=owner_a,
        full_name="Chủ A",
        statement_text="...",
    )
    ChannelMember.objects.create(channel=channel, user=admin_a)
    FakePersonalAdapter.live.add(channel.pk)
    return channel


def _history(channel):
    contact = ContactFactory(channel=channel)
    conversation = ConversationFactory(contact=contact)
    message = MessageFactory(conversation=conversation, content="mẹ ơi mẹ đang làm gì thế?")
    approval = ApprovalFactory(message=message, conversation=conversation, contact=contact)
    memory = LongTermMemoryFactory(contact=contact)
    ShortTermMemory.objects.create(
        tenant=channel.tenant,
        conversation=conversation,
        context_summary="Bé nhắn nhầm cho anh Sơn",
        expires_at=timezone.now() + timedelta(days=1),
    )
    return contact, conversation, message, approval, memory


@override_settings(ZALO_PERSONAL_UNOFFICIAL_ENABLED=True)
def test_move_hands_over_history_and_hides_it_from_old_owner(
    wrong_tenant_channel, tenant_a, tenant_b, client_a, client_b
):
    contact, conversation, message, approval, memory = _history(wrong_tenant_channel)
    # A record of the source tenant on another channel must stay put.
    own = ConversationFactory(contact=ContactFactory(channel=ChannelFactory(tenant=tenant_a)))

    channel, counts = move_channel_to_tenant(wrong_tenant_channel, tenant_b)

    assert channel.tenant_id == tenant_b.pk
    for model, pk in (
        (Contact, contact.pk),
        (Conversation, conversation.pk),
        (Message, message.pk),
        (ApprovalQueue, approval.pk),
    ):
        assert model.objects.get(pk=pk).tenant_id == tenant_b.pk, model
    # Memories were written with the old owner's persona ("anh Sơn", "not your mother").
    assert not LongTermMemory.objects.filter(pk=memory.pk).exists()
    assert not ShortTermMemory.objects.filter(conversation=conversation).exists()
    assert Conversation.objects.get(pk=own.pk).tenant_id == tenant_a.pk
    assert counts["conversations.Conversation"] == 1

    # Old owner sees nothing of it any more; the new owner does.
    assert client_a.get(f"/api/conversations/{conversation.pk}/").status_code == 404
    assert client_a.get(f"/api/channels/{channel.pk}/").status_code == 404
    ids_a = [c["id"] for c in client_a.get("/api/conversations/").json()["results"]]
    assert conversation.pk not in ids_a and own.pk in ids_a
    assert client_b.get(f"/api/conversations/{conversation.pk}/").status_code == 200

    # The new owner must log in and sign the risk statement themselves (rule 2).
    assert channel.pk not in FakePersonalAdapter.live
    assert channel.session_data == ""
    assert channel.status == Channel.Status.DISCONNECTED
    assert channel.mode == "assist"
    assert "logged_in_by" not in channel.config
    assert channel.config["zalo_account_id"] == "acc-quyen"
    assert not channel.risk_acknowledged
    assert not ChannelMember.objects.filter(channel=channel).exists()

    assert AuditLog.objects.filter(tenant=tenant_a, action="channel.moved_out").exists()
    assert AuditLog.objects.filter(tenant=tenant_b, action="channel.moved_in").exists()


@override_settings(ZALO_PERSONAL_UNOFFICIAL_ENABLED=True)
def test_move_with_drop_history_deletes_conversations(wrong_tenant_channel, tenant_b):
    contact, conversation, message, *_ = _history(wrong_tenant_channel)

    move_channel_to_tenant(wrong_tenant_channel, tenant_b, drop_history=True)

    assert not Contact.objects.filter(pk=contact.pk).exists()
    assert not Conversation.objects.filter(pk=conversation.pk).exists()
    assert not Message.objects.filter(pk=message.pk).exists()


def test_move_to_same_tenant_is_refused(tenant_a):
    channel = ChannelFactory(tenant=tenant_a)
    with pytest.raises(ValueError):
        move_channel_to_tenant(channel, tenant_a)


@override_settings(ZALO_PERSONAL_UNOFFICIAL_ENABLED=True)
def test_command_dry_run_changes_nothing_then_applies(wrong_tenant_channel, tenant_b, capsys):
    _, conversation, *_ = _history(wrong_tenant_channel)

    call_command("move_channel_to_tenant", wrong_tenant_channel.pk, tenant_b.slug)
    assert "Dry run" in capsys.readouterr().out
    conversation.refresh_from_db()
    assert conversation.tenant_id == wrong_tenant_channel.tenant_id

    call_command("move_channel_to_tenant", wrong_tenant_channel.pk, tenant_b.slug, "--yes")
    conversation.refresh_from_db()
    assert conversation.tenant_id == tenant_b.pk


def test_command_rejects_unknown_targets(tenant_a):
    channel = ChannelFactory(tenant=tenant_a)
    with pytest.raises(CommandError):
        call_command("move_channel_to_tenant", 99999, tenant_a.slug)
    with pytest.raises(CommandError):
        call_command("move_channel_to_tenant", channel.pk, "nope")
    with pytest.raises(CommandError):
        call_command("move_channel_to_tenant", channel.pk, tenant_a.slug)
