# ruff: noqa: F811  (fixtures imported from test_personal)
"""Two-machine mode and personal Zalo: the standby machine never uses the Zalo session."""

from __future__ import annotations

import httpx
import pytest
from django.test import override_settings

from apps.channels.providers import get_provider
from apps.channels.providers.http import use_transport
from apps.channels.providers.personal_unofficial import control
from apps.channels.providers.personal_unofficial.adapter import SidecarAdapter, SidecarStandby
from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
from apps.channels.providers.personal_unofficial.tasks import ensure_personal_sessions
from apps.channels.tests.test_personal import (  # noqa: F401 - fixtures
    _reset_fake,
    conversation,
    enabled,
    live,
    personal,
)
from common import cluster

pytestmark = pytest.mark.django_db

STANDBY = override_settings(CLUSTER_ENABLED=True, CLUSTER_NODE_NAME="PC-02")


def test_standby_machine_does_not_send_and_does_not_count_a_failure(enabled, conversation):
    with STANDBY:
        result = get_provider(conversation.channel).send_text("zuid-khach-1", "Dạ")
    assert not result.ok and result.error == "cluster:standby"
    assert result.retry_after_seconds == 20
    conversation.channel.refresh_from_db()
    assert not (conversation.channel.config or {}).get("consecutive_failures")
    assert FakePersonalAdapter.sent == []


def test_active_machine_sends(enabled, conversation):
    with STANDBY:
        cluster.try_acquire("primary", "PC-02", 30)
        assert get_provider(conversation.channel).send_text("zuid-khach-1", "Dạ").ok


def test_keep_alive_skips_on_standby(enabled, live):
    with STANDBY:
        assert ensure_personal_sessions() == {"standby": 1}


def test_qr_login_and_resume_refused_on_standby(enabled, personal, owner_a):
    with STANDBY:
        with pytest.raises(control.PersonalChannelError, match="dự phòng"):
            control.start_login(personal, owner_a)
        with pytest.raises(control.PersonalChannelError, match="dự phòng"):
            control.resume(personal, owner_a)


def test_sidecar_standby_answer_is_not_a_restriction(enabled, conversation):
    live = conversation.channel

    def handler(request):
        return httpx.Response(409, json={"error": "standby"})

    with use_transport(httpx.MockTransport(handler)):
        with pytest.raises(SidecarStandby):
            SidecarAdapter().ensure_session(live)
        with override_settings(ZALO_CHANNEL_BACKEND="real"):
            result = get_provider(live).send_text("zuid-khach-1", "Dạ")
    assert result.error == "cluster:standby" and result.retry_after_seconds == 20
    live.refresh_from_db()
    assert live.status == "active"  # not auto-stopped
