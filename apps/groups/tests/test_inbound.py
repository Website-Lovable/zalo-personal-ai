import pytest
from django.utils import timezone

from apps.channels.providers.base import ChannelEvent, InboundMessage
from apps.groups.inbound import handle_group_message
from apps.groups.models import GroupStatus, ZaloGroup
from tests.factories import ChannelFactory

pytestmark = pytest.mark.django_db


def _event(group_id="g1", sender_name="Phan Quỳnh", msg_id="m1", **raw):
    message = InboundMessage(
        sender_id="u9",
        text="anh sơn ơi",
        message_id=msg_id,
        sent_at=timezone.now(),
        sender_name=sender_name,
        raw={"group_id": group_id, **raw},
    )
    return ChannelEvent(
        kind="group_message",
        event_name="group_message",
        dedupe_key=f"group:{group_id}:{msg_id}",
        user_id=group_id,
        message=message,
    )


def test_a_members_name_never_becomes_the_groups_name():
    # Field report (2026-12-03): "TEST NHÓM AI" was renamed to the sender's name ("Phan
    # Quỳnh") by the last message that arrived.
    channel = ChannelFactory(channel_type="zalo_personal")
    ZaloGroup.objects.create(
        tenant=channel.tenant,
        channel=channel,
        zalo_group_id="g1",
        name="TEST NHÓM AI",
        status=GroupStatus.ACTIVE,
    )
    assert handle_group_message(channel, _event(mentions_me=False)) is True
    assert ZaloGroup.objects.get(zalo_group_id="g1").name == "TEST NHÓM AI"


def test_a_group_first_seen_from_a_message_has_no_made_up_name():
    channel = ChannelFactory(channel_type="zalo_personal")
    handle_group_message(channel, _event(group_id="g-new"))
    assert ZaloGroup.objects.get(zalo_group_id="g-new").name == ""
