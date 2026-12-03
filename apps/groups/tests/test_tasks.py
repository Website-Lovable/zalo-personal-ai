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
