import pytest
from django.utils import timezone

from apps.channels.providers.base import ChannelEvent, InboundMessage
from apps.groups.inbound import handle_group_message
from apps.groups.models import GroupStatus, ZaloGroup
from tests.factories import ChannelFactory

pytestmark = pytest.mark.django_db


def _event(
    group_id="g1",
    sender_name="Phan Quỳnh",
    msg_id="m1",
    outbound=False,
    cli_msg_id="",
    text="anh sơn ơi",
    **raw,
):
    message = InboundMessage(
        sender_id="u9",
        text=text,
        message_id=msg_id,
        sent_at=timezone.now(),
        sender_name=sender_name,
        raw={"group_id": group_id, **raw},
        cli_message_id=cli_msg_id,
    )
    return ChannelEvent(
        kind="group_message",
        event_name="group_message",
        dedupe_key=f"group:{group_id}:{msg_id}",
        user_id=group_id,
        message=message,
        outbound=outbound,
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


def _active_group(channel):
    return ZaloGroup.objects.create(
        tenant=channel.tenant,
        channel=channel,
        zalo_group_id="g1",
        status=GroupStatus.ACTIVE,
    )


def test_zalos_echo_of_the_assistants_own_reply_is_not_stored_twice():
    # Field report (2026-12-03): each reply was stored twice (ours + Zalo's echo), so 2 replies
    # used up a budget of 4 and the next direct @ got silence.
    from apps.groups.models import GroupMessage

    channel = ChannelFactory(channel_type="zalo_personal")
    group = _active_group(channel)
    GroupMessage.objects.create(
        tenant=group.tenant,
        group=group,
        direction=GroupMessage.Direction.OUTBOUND,
        zalo_msg_id="out1",
        text="@Lan xin chào",
        idempotency_key="zalogroup-out:1",
        zalo_timestamp=timezone.now(),
    )
    echo = _event(msg_id="out1", outbound=True)
    assert handle_group_message(channel, echo) is False
    assert GroupMessage.objects.filter(group=group).count() == 1


def test_the_echo_of_our_own_message_records_the_second_zalo_id():
    """Zalo trả hai mã cho một tin: lúc gửi chỉ có ``msgId``, bản dội mới mang ``cliMsgId``.

    Thiếu mã thứ hai thì "khách reply dưới tin quà nào" không bao giờ tra ra được món nào.
    """
    from apps.groups.models import GroupMessage

    channel = ChannelFactory(channel_type="zalo_personal")
    group = _active_group(channel)
    sent = GroupMessage.objects.create(
        tenant=group.tenant,
        group=group,
        direction=GroupMessage.Direction.OUTBOUND,
        zalo_msg_id="out1",
        text="🎁 Quà AI 9h Thứ Ba",
        idempotency_key="zalogroup-out:gift:1:1",
        zalo_timestamp=timezone.now(),
    )
    echo = _event(msg_id="out1", outbound=True, cli_msg_id="1797442087546", text=sent.text)
    assert handle_group_message(channel, echo) is False
    sent.refresh_from_db()
    assert sent.zalo_cli_msg_id == "1797442087546"
    assert GroupMessage.objects.filter(group=group).count() == 1


def test_a_direct_ask_over_the_budget_still_gets_a_held_draft(
    monkeypatch, django_capture_on_commit_callbacks
):
    from apps.groups import tasks

    queued = []
    monkeypatch.setattr(tasks.generate_group_reply_draft, "delay", queued.append)
    channel = ChannelFactory(channel_type="zalo_personal")
    group = _active_group(channel)
    group.max_replies_per_hour = 1
    group.save()
    from apps.groups.models import GroupMessage

    GroupMessage.objects.create(
        tenant=group.tenant,
        group=group,
        direction=GroupMessage.Direction.OUTBOUND,
        idempotency_key="zalogroup-out:1",
        zalo_timestamp=timezone.now(),
    )
    with django_capture_on_commit_callbacks(execute=True):
        assert handle_group_message(channel, _event(mentions_me=True)) is True
    assert len(queued) == 1
