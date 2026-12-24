"""A channel with AI switched off says nothing in its Zalo groups either."""

import pytest

from apps.channels.models import Channel
from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
from apps.gifts import services as gift_services
from apps.gifts import tasks as gift_tasks
from apps.gifts.models import GiftPost
from apps.gifts.tests.test_programme import _approved_post, _group
from apps.groups import tasks
from apps.groups.inbound import handle_group_message
from apps.groups.models import GroupMessage, GroupReplyDraft

from .test_inbound import _event
from .test_tasks import _message

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _reset():
    FakePersonalAdapter.reset()
    yield
    FakePersonalAdapter.reset()


def _off(channel):
    Channel.objects.filter(pk=channel.pk).update(mode="off")
    channel.refresh_from_db()


def test_no_draft_and_no_send():
    message = _message()
    message.group.auto_send = True
    message.group.save()
    _off(message.group.channel)
    tasks.generate_group_reply_draft(message.pk)
    assert not GroupReplyDraft.objects.exists() and FakePersonalAdapter.group_sent == []


def test_a_queued_reply_is_held_not_sent():
    message = _message()
    draft = GroupReplyDraft.objects.create(
        tenant=message.tenant, group=message.group, trigger_message=message, draft_text="Dạ"
    )
    _off(message.group.channel)
    tasks.auto_send_group_draft(draft.pk)
    draft.refresh_from_db()
    assert draft.status == GroupReplyDraft.Status.PENDING and "tắt" in draft.hold_reason
    assert FakePersonalAdapter.group_sent == []


def test_messages_are_still_stored(django_capture_on_commit_callbacks):
    group = _message().group
    _off(group.channel)
    before = GroupMessage.objects.count()
    with django_capture_on_commit_callbacks(execute=True):
        handle_group_message(
            group.channel,
            _event(group.zalo_group_id, msg_id="m-off", text="Học phí?", mentions_me=True),
        )
    assert GroupMessage.objects.count() == before + 1
    assert not GroupReplyDraft.objects.exists() and FakePersonalAdapter.group_sent == []


def test_no_gift_posts_from_an_off_channel():
    group = _group()
    post = _approved_post(group, slot=GiftPost.Slot.SAT)
    assert gift_services.eligible_groups(group.tenant) == [group]
    _off(group.channel)
    assert gift_services.eligible_groups(group.tenant) == []
    gift_tasks.post_gift_to_group(post.items.first().pk, group.pk)
    assert FakePersonalAdapter.group_sent == []
