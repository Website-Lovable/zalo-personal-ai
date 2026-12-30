"""Đợt A: trạng thái kênh nói đúng sự thật, tên máy đọc được, thẻ sự cố có đường đi tiếp."""

import pytest
from django.utils import timezone

from apps.channels.models import Channel
from apps.ops import health
from tests.factories import ChannelFactory, TenantFactory

pytestmark = pytest.mark.django_db


def _row(tenant, name):
    return next(r for r in health.channel_rows(tenant, probe_sidecar=False) if r["name"] == name)


def test_active_but_never_connected_is_not_called_hoat_dong():
    tenant = TenantFactory()
    ChannelFactory(tenant=tenant, name="OA chưa nối", status="active", connected_at=None)
    row = _row(tenant, "OA chưa nối")
    assert row["level"] == "warn"
    assert row["down_reason"] == "never_connected"
    assert row["headline"] == "Chưa kết nối"
    assert row["headline_kind"] != "ok"


def test_connected_and_busy_channel_is_green():
    from tests.factories import ContactFactory, ConversationFactory, MessageFactory

    tenant = TenantFactory()
    ch = ChannelFactory(
        tenant=tenant, name="Kênh chạy", status="active", connected_at=timezone.now()
    )
    MessageFactory(conversation=ConversationFactory(contact=ContactFactory(channel=ch)))
    row = _row(tenant, "Kênh chạy")
    assert (row["headline"], row["headline_kind"]) == ("Hoạt động · Bình thường", "ok")


@pytest.mark.parametrize(
    ("status", "headline"),
    [
        (Channel.Status.DISCONNECTED, "Chưa kết nối"),
        (Channel.Status.RESTRICTED, "Bị hạn chế / đã dừng"),
        (Channel.Status.PAUSED, "Tạm dừng"),
    ],
)
def test_every_broken_state_has_its_own_words(status, headline):
    tenant = TenantFactory()
    ChannelFactory(tenant=tenant, name="Kênh", status=status, connected_at=timezone.now())
    row = _row(tenant, "Kênh")
    assert row["headline"] == headline
    assert row["headline_kind"] != "ok"


def test_machine_name_says_when_nobody_named_it(settings):
    settings.CLUSTER_NODE_NAME_SET = False
    assert health.machines()["node_named"] is False
    settings.CLUSTER_NODE_NAME_SET = True
    assert health.machines()["node_named"] is True


def test_session_probe_is_asked_once_for_a_few_seconds(monkeypatch):
    """Kênh Zalo và Sức khỏe cùng đọc một nguồn, nên phải không hỏi sidecar hai lần."""
    tenant = TenantFactory()
    ch = ChannelFactory(
        tenant=tenant,
        channel_type="zalo_personal",
        name="Zalo phụ",
        status="active",
        connected_at=timezone.now(),
    )
    calls = []
    monkeypatch.setattr(health, "_probe_session", lambda c: calls.append(c.pk) or True)
    assert health._session_live(ch) is True
    assert health._session_live(ch) is True
    assert calls == [ch.pk]


def test_connected_channel_nobody_has_written_to_is_still_normal():
    tenant = TenantFactory()
    ChannelFactory(tenant=tenant, name="Kênh vắng", status="active", connected_at=timezone.now())
    row = _row(tenant, "Kênh vắng")
    assert (row["level"], row["headline_kind"]) == ("ok", "ok")
    assert row["headline"] == "Hoạt động · Bình thường"
    assert (row["problem"], row["fix"], row["fix_href"]) == ("", "", "")


def test_unreachable_connector_is_not_called_normal(monkeypatch, settings):
    settings.ZALO_PERSONAL_UNOFFICIAL_ENABLED = True
    settings.ZALO_PERSONAL_EMERGENCY_STOP = False
    tenant = TenantFactory()
    ch = ChannelFactory(
        tenant=tenant, channel_type="zalo_personal", name="Zalo", connected_at=timezone.now()
    )
    Channel.objects.filter(pk=ch.pk).update(status="active")
    monkeypatch.setattr(health, "_session_live", lambda c: None)
    monkeypatch.setattr(health, "sidecar", lambda: {"level": "bad"})
    row = health.channel_rows(tenant)[0]
    assert (row["headline"], row["headline_kind"]) == ("Chưa kiểm tra được kết nối", "warn")
    assert row["down_reason"] is None  # no alert storm while the connector restarts
