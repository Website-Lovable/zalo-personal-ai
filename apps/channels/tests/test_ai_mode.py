"""The per-channel AI switch: who may use it, and that a stop/resume never undoes it."""

import pytest
from django.test import override_settings

from apps.channels.models import Channel, ChannelRiskAcknowledgement
from apps.channels.providers.personal_unofficial import control
from common.models import AuditLog
from conftest import auth_client
from tests.factories import ChannelFactory, UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def mine(tenant_a, owner_a):
    channel = ChannelFactory(
        tenant=tenant_a, channel_type="zalo_personal", status="active", session_data="s"
    )
    ChannelRiskAcknowledgement.objects.create(
        tenant=tenant_a, channel=channel, acknowledged_by=owner_a, full_name="A", statement_text="x"
    )
    return channel


def _switch(client, channel, mode):
    response = client.patch(f"/api/channels/{channel.pk}/", {"mode": mode}, format="json")
    channel.refresh_from_db()
    return response


@pytest.mark.parametrize("on", ["auto", "assist"])
def test_owner_switches_off_and_on(client_a, mine, on):
    assert _switch(client_a, mine, "off").status_code == 200 and mine.ai_off
    assert _switch(client_a, mine, on).status_code == 200 and mine.mode == on
    assert AuditLog.objects.filter(action="channel.updated", object_id=str(mine.pk)).count() == 2


def test_admin_may_switch_off_but_not_on(mine, tenant_a):
    admin = auth_client(UserFactory(tenant=tenant_a, role="admin"))
    assert _switch(admin, mine, "off").status_code == 200
    assert _switch(admin, mine, "auto").status_code == 403
    assert _switch(admin, mine, "assist").status_code == 403
    assert mine.mode == "off"
    # Everything else about an off channel stays editable for the admin.
    assert (
        admin.patch(f"/api/channels/{mine.pk}/", {"name": "Tên mới"}, format="json").status_code
        == 200
    )


def test_staff_cannot_touch_the_switch(mine, tenant_a):
    staff = auth_client(UserFactory(tenant=tenant_a, role="staff"))
    assert _switch(staff, mine, "off").status_code == 403 and mine.mode == "assist"


def test_another_tenants_owner_cannot_switch_my_channel(client_a, client_b, mine):
    assert _switch(client_b, mine, "off").status_code == 404 and mine.mode == "assist"
    _switch(client_a, mine, "off")
    assert _switch(client_b, mine, "assist").status_code == 404 and mine.mode == "off"


def test_switching_one_channel_leaves_the_others_alone(client_a, mine, tenant_a, tenant_b):
    assistant = ChannelFactory(tenant=tenant_a, mode="auto")
    foreign = ChannelFactory(tenant=tenant_b, mode="auto")
    _switch(client_a, mine, "off")
    assistant.refresh_from_db()
    foreign.refresh_from_db()
    assert assistant.mode == foreign.mode == "auto"


def test_auto_still_needs_the_risk_acknowledgement(client_a, tenant_a):
    channel = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal")
    assert _switch(client_a, channel, "off").status_code == 200
    assert _switch(client_a, channel, "auto").status_code == 400 and channel.mode == "off"


@override_settings(ZALO_PERSONAL_UNOFFICIAL_ENABLED=True)
@pytest.mark.parametrize("stop", ["emergency", "auto"])
def test_off_survives_a_stop_and_resume(client_a, mine, owner_a, stop):
    _switch(client_a, mine, "off")
    if stop == "emergency":
        control.emergency_stop(mine, owner_a, "thử")
    else:
        control.auto_stop(mine, "blocked", "x")
    mine.refresh_from_db()
    assert mine.mode == "off", "a stop must not turn the AI back into a drafter"
    control.resume(mine, owner_a, restriction_reviewed=True)
    mine.refresh_from_db()
    assert mine.status == Channel.Status.ACTIVE and mine.mode == "off"


@override_settings(ZALO_PERSONAL_UNOFFICIAL_ENABLED=True)
def test_a_choice_made_while_stopped_wins_over_the_mode_before_the_stop(client_a, mine, owner_a):
    _switch(client_a, mine, "auto")
    control.auto_stop(mine, "kicked", "3003")
    assert _switch(client_a, mine, "off").status_code == 200
    control.resume(mine, owner_a, restriction_reviewed=True)
    mine.refresh_from_db()
    assert mine.mode == "off"
