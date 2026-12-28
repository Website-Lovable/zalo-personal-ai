import pytest
from django.utils import timezone

from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
from apps.groups.models import GroupMessage, GroupReplyDraft, GroupStatus, ZaloGroup
from apps.groups.tasks import generate_group_reply_draft
from tests.factories import ChannelFactory

pytestmark = pytest.mark.django_db


def _message(**kwargs):
    channel = kwargs.pop("channel", None) or ChannelFactory(channel_type="zalo_personal")
    group = ZaloGroup.objects.create(
        tenant=channel.tenant,
        channel=channel,
        zalo_group_id="g1",
        status=GroupStatus.ACTIVE,
        auto_send=kwargs.pop("auto_send", False),
    )
    defaults = {
        "tenant": group.tenant,
        "group": group,
        "direction": GroupMessage.Direction.INBOUND,
        "zalo_msg_id": "m1",
        "from_zalo_uid": "u1",
        "from_name": "Lan",
        "text": "Học phí bao nhiêu ạ?",
        "mentions_me": True,
        "idempotency_key": "test:task:trigger",
        "zalo_timestamp": timezone.now(),
    }
    defaults.update(kwargs)
    return GroupMessage.objects.create(**defaults)


def test_generate_group_reply_draft_leaves_it_pending_by_default():
    message = _message()
    generate_group_reply_draft(message.pk)
    draft = GroupReplyDraft.objects.get(trigger_message=message)
    assert draft.status == GroupReplyDraft.Status.PENDING


def test_generate_group_reply_draft_skips_when_ai_turn_limit_reached():
    message = _message()
    message.tenant.settings = {"limits": {"max_ai_turns_month": 0}}
    message.tenant.save(update_fields=["settings"])
    generate_group_reply_draft(message.pk)
    assert not GroupReplyDraft.objects.filter(trigger_message=message).exists()


def test_generate_group_reply_draft_auto_sends_when_the_group_has_it_on():
    FakePersonalAdapter.reset()
    message = _message(auto_send=True)
    generate_group_reply_draft(message.pk)
    draft = GroupReplyDraft.objects.get(trigger_message=message)
    assert draft.status == GroupReplyDraft.Status.SENT
    assert draft.handled_by is None
    assert FakePersonalAdapter.group_sent == [
        (message.group.channel_id, "g1", f"@Lan {draft.draft_text}")
    ]


def test_a_failed_auto_send_leaves_the_draft_pending_with_the_reason():
    FakePersonalAdapter.reset()
    FakePersonalAdapter.fail_next_group_send("error")
    message = _message(auto_send=True)
    generate_group_reply_draft(message.pk)
    draft = GroupReplyDraft.objects.get(trigger_message=message)
    assert draft.status == GroupReplyDraft.Status.PENDING
    assert "fake group send error" in draft.hold_reason


def test_auto_send_quotes_the_message_it_answers_with_its_sender_and_time():
    FakePersonalAdapter.reset()
    message = _message(auto_send=True)
    generate_group_reply_draft(message.pk)
    (quote,) = FakePersonalAdapter.group_quotes
    assert quote["msg_id"] == "m1"
    assert quote["from_id"] == "u1"
    assert quote["text"] == "Học phí bao nhiêu ạ?"
    assert quote["ts_ms"] == int(message.zalo_timestamp.timestamp() * 1000)


def test_a_second_auto_reply_in_quick_succession_is_queued_not_dropped(settings, monkeypatch):
    from apps.groups import tasks
    from apps.groups.models import GroupMessage

    settings.ZALO_GROUP_SEND_GAP_SECONDS = (5, 10)
    FakePersonalAdapter.reset()
    message = _message(auto_send=True)
    GroupMessage.objects.create(
        tenant=message.tenant,
        group=message.group,
        direction=GroupMessage.Direction.OUTBOUND,
        idempotency_key="zalogroup-out:0",
        zalo_timestamp=timezone.now(),
    )
    scheduled = []
    monkeypatch.setattr(
        tasks.auto_send_group_draft,
        "apply_async",
        lambda args, countdown: scheduled.append((args, countdown)),
    )
    generate_group_reply_draft(message.pk)
    draft = GroupReplyDraft.objects.get(trigger_message=message)
    assert draft.status == GroupReplyDraft.Status.PENDING
    assert draft.hold_reason.startswith("Xếp hàng gửi")
    assert scheduled and 0 < scheduled[0][1] <= 10
    # When its turn comes the queued draft goes out.
    tasks.auto_send_group_draft(draft.pk)
    draft.refresh_from_db()
    assert draft.status == GroupReplyDraft.Status.SENT


def test_a_queued_draft_a_human_already_rejected_is_not_sent(settings):
    from apps.groups import tasks

    FakePersonalAdapter.reset()
    message = _message(auto_send=True)
    generate_group_reply_draft(message.pk)  # no prior send -> goes out at once
    draft = GroupReplyDraft.objects.get(trigger_message=message)
    draft.status = GroupReplyDraft.Status.REJECTED
    draft.save()
    before = len(FakePersonalAdapter.group_sent)
    tasks.auto_send_group_draft(draft.pk)
    assert len(FakePersonalAdapter.group_sent) == before
