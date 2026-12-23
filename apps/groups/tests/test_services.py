import pytest
from django.utils import timezone

from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
from apps.groups.models import GroupMessage, GroupStatus, ZaloGroup
from apps.groups.services import SyncFailed, decide, get_or_create_group, mark_removed, sync_groups
from tests.factories import ChannelFactory

pytestmark = pytest.mark.django_db


def _group(**kwargs):
    channel = kwargs.pop("channel", None) or ChannelFactory(channel_type="zalo_personal")
    defaults = {
        "tenant": channel.tenant,
        "channel": channel,
        "zalo_group_id": "g1",
        "status": GroupStatus.ACTIVE,
    }
    defaults.update(kwargs)
    return ZaloGroup.objects.create(**defaults)


def _inbound(group, **kwargs):
    defaults = {
        "tenant": group.tenant,
        "group": group,
        "direction": GroupMessage.Direction.INBOUND,
        "zalo_msg_id": "m1",
        "idempotency_key": f"test:{group.pk}:{kwargs.get('zalo_msg_id', 'm1')}",
        "zalo_timestamp": timezone.now(),
    }
    defaults.update(kwargs)
    return GroupMessage.objects.create(**defaults)


def test_get_or_create_group_is_idempotent_and_updates_name():
    channel = ChannelFactory(channel_type="zalo_personal")
    g1 = get_or_create_group(channel, "g1", "Lớp cũ")
    assert g1.status == GroupStatus.OFF  # off until an owner enables it
    g2 = get_or_create_group(channel, "g1", "Lớp mới")
    assert g1.pk == g2.pk
    g2.refresh_from_db()
    assert g2.name == "Lớp mới"


def test_silent_unless_group_is_active():
    group = _group(status=GroupStatus.OFF)
    message = _inbound(group, mentions_me=True)
    decision = decide(group, message)
    assert decision.should_reply is False
    assert decision.reason == "group_not_active"


def test_silent_on_plain_chatter_between_members():
    group = _group()
    message = _inbound(group, mentions_me=False, replies_to_me=False)
    decision = decide(group, message)
    assert decision.should_reply is False
    assert decision.reason == "no_direct_signal"


def test_replies_when_mentioned_or_quoted():
    group = _group()
    mentioned = _inbound(group, mentions_me=True, zalo_msg_id="m2")
    assert decide(group, mentioned).should_reply is True
    quoted = _inbound(group, replies_to_me=True, zalo_msg_id="m3")
    decision = decide(group, quoted)
    assert decision.should_reply is True
    assert decision.reason == "quoted"


def test_never_more_than_the_hourly_speech_budget():
    group = _group(max_replies_per_hour=2)
    message = _inbound(group, mentions_me=True, zalo_msg_id="trigger")
    for i in range(2):
        GroupMessage.objects.create(
            tenant=group.tenant,
            group=group,
            direction=GroupMessage.Direction.OUTBOUND,
            idempotency_key=f"zalogroup-out:{i}",
            zalo_timestamp=timezone.now(),
        )
    decision = decide(group, message)
    assert decision.should_reply is False
    assert decision.reason == "rate_hour"


def test_own_message_in_the_group_never_triggers_a_reply():
    group = _group()
    message = _inbound(
        group, direction=GroupMessage.Direction.OUTBOUND, mentions_me=True, zalo_msg_id="own"
    )
    decision = decide(group, message)
    assert decision.should_reply is False
    assert decision.reason == "own_message"


def test_mark_removed_stops_the_group():
    group = _group()
    result = mark_removed(group.channel, group.zalo_group_id)
    group.refresh_from_db()
    assert group.status == GroupStatus.REMOVED
    assert group.removed_at is not None
    assert result.pk == group.pk


def test_mark_removed_unknown_group_is_a_no_op():
    channel = ChannelFactory(channel_type="zalo_personal")
    assert mark_removed(channel, "nonexistent") is None


def test_sync_groups_creates_and_updates_from_the_zalo_account():
    FakePersonalAdapter.reset()
    channel = ChannelFactory(channel_type="zalo_personal")
    existing = get_or_create_group(channel, "g1", "Tên cũ")
    FakePersonalAdapter.group_sync_results[channel.pk] = [
        {"group_id": "g1", "name": "Tên mới", "member_count": 20},
        {"group_id": "g2", "name": "Lớp mới", "member_count": 5},
    ]
    groups = sync_groups(channel)
    assert {g.zalo_group_id for g in groups} == {"g1", "g2"}
    existing.refresh_from_db()
    assert existing.name == "Tên mới"
    assert existing.member_count == 20
    assert ZaloGroup.objects.filter(channel=channel, zalo_group_id="g2").exists()


def test_sync_groups_raises_when_the_sidecar_fails():
    FakePersonalAdapter.reset()
    FakePersonalAdapter.fail_next_sync("sidecar unreachable")
    channel = ChannelFactory(channel_type="zalo_personal")
    with pytest.raises(SyncFailed):
        sync_groups(channel)


def test_sync_groups_turns_an_expired_zalo_session_into_a_readable_reason():
    """Trước 24/12/2026 lỗi này lọt ra thành trang 500: giao diện chỉ hiện khối đỏ HTML."""
    FakePersonalAdapter.reset()
    FakePersonalAdapter.restrict_next_sync("session_expired")
    channel = ChannelFactory(channel_type="zalo_personal")

    with pytest.raises(SyncFailed) as exc:
        sync_groups(channel)

    assert "Quét lại mã QR" in str(exc.value)
    channel.refresh_from_db()
    assert (channel.config or {}).get("auto_stopped", {}).get("kind") == "session_expired"


def test_sync_groups_names_an_unknown_restriction_instead_of_crashing():
    FakePersonalAdapter.reset()
    FakePersonalAdapter.restrict_next_sync("mot_kieu_moi")
    channel = ChannelFactory(channel_type="zalo_personal")

    with pytest.raises(SyncFailed, match="mot_kieu_moi"):
        sync_groups(channel)


def test_zalos_echo_of_our_own_reply_does_not_count_against_the_budget():
    group = _group(max_replies_per_hour=2)
    message = _inbound(group, mentions_me=True, zalo_msg_id="trigger")
    # One reply we sent plus the echo Zalo sent back for it = still one reply.
    for key in ("zalogroup-out:1", "zalogroup:echo:1"):
        GroupMessage.objects.create(
            tenant=group.tenant,
            group=group,
            direction=GroupMessage.Direction.OUTBOUND,
            idempotency_key=key,
            zalo_timestamp=timezone.now(),
        )
    assert decide(group, message).should_reply is True


def test_zero_means_no_limit_on_replies():
    group = _group(max_replies_per_hour=0, max_replies_per_day=0)
    message = _inbound(group, mentions_me=True, zalo_msg_id="trigger")
    for i in range(30):
        GroupMessage.objects.create(
            tenant=group.tenant,
            group=group,
            direction=GroupMessage.Direction.OUTBOUND,
            idempotency_key=f"zalogroup-out:{i}",
            zalo_timestamp=timezone.now(),
        )
    assert decide(group, message).should_reply is True
