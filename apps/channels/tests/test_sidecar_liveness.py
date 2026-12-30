"""A session the sidecar still holds but whose socket stayed closed is not a live one."""

from datetime import UTC, datetime, timedelta

import pytest

from apps.channels.providers.personal_unofficial.adapter import SidecarAdapter
from tests.factories import ChannelFactory

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("state", "live"),
    [
        ({"live": True, "connected": True, "quiet_minutes": 60}, True),
        ({"live": True, "connected": False, "quiet_minutes": 1}, True),  # reopening
        ({"live": True, "connected": False, "quiet_minutes": 6}, False),  # dead socket
        ({"live": True, "connected": False, "quiet_minutes": None}, True),  # just attached
        ({"live": True}, True),  # sidecar older than the field
        ({"live": False}, False),
    ],
)
def test_a_session_with_a_dead_socket_is_not_live(monkeypatch, state, live):
    minutes = state.pop("quiet_minutes", None)
    if minutes is not None:
        at = datetime.now(UTC) - timedelta(minutes=minutes)
        state["last_alive_at"] = at.isoformat().replace("+00:00", "Z")  # as Node writes it
    adapter = SidecarAdapter()
    monkeypatch.setattr(adapter, "_request", lambda *a, **k: (200, state))
    channel = ChannelFactory(channel_type="zalo_personal")
    assert adapter.session_live(channel) is live
