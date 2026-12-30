"""V6.0 GĐ4: health page, urgent alerts, plan quota, 5-step setup + industry templates."""

import re
from datetime import timedelta
from unittest import mock

import pytest
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import override_settings
from django.utils import timezone

from apps.ai_engine.models import AIReplyLog, CommunicationStyle, OwnerProfile
from apps.integrations.crs.models import CRSSettings
from apps.ops import health
from apps.ops.models import AlertSettings, SystemHeartbeat, UrgentAlert
from apps.ops.tasks import watch_channels
from apps.permissions.models import ApprovalQueue
from conftest import auth_client
from tests.factories import (
    ApprovalFactory,
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    MessageFactory,
    TenantFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def sent(monkeypatch):
    """Capture Zalo alerts instead of sending them."""
    calls = []

    def fake(config, text):
        calls.append((config.notify_channel.pk, config.notify_zalo_user_id, text))
        return "zalo:ok"

    monkeypatch.setattr("apps.integrations.crs.services.notify_owner_zalo", fake)
    return calls


def _owner_with_alert_target(**kwargs):
    owner = UserFactory(role="owner")
    sender = ChannelFactory(tenant=owner.tenant, status="active", name="Trợ lý báo tin")
    AlertSettings.objects.create(
        tenant=owner.tenant, notify_channel=sender, notify_zalo_user_id="owner-zalo", **kwargs
    )
    return owner, sender


# --- Health page --------------------------------------------------------------------------


def test_health_lists_each_channel_problem_with_a_fix():
    owner = UserFactory(role="owner")
    ok = ChannelFactory(
        tenant=owner.tenant, status="active", name="Kênh chạy tốt", connected_at=timezone.now()
    )
    MessageFactory(conversation=ConversationFactory(contact=ContactFactory(channel=ok)))
    down = ChannelFactory(tenant=owner.tenant, status="disconnected", name="Kênh rớt")
    stopped = ChannelFactory(
        tenant=owner.tenant,
        status="restricted",
        name="Kênh bị chặn",
        config={"auto_stopped": {"kind": "kicked", "at": "2026-12-07T08:00:00+00:00"}},
    )
    quiet = ChannelFactory(
        tenant=owner.tenant, status="active", name="Kênh im", connected_at=timezone.now()
    )

    data = auth_client(owner).get("/api/ops/health/").json()

    rows = {r["name"]: r for r in data["channels"]["items"]}
    assert rows["Kênh chạy tốt"]["level"] == "ok"
    assert rows["Kênh rớt"]["level"] == "bad"
    assert rows["Kênh rớt"]["fix_href"] == f"#/channels/{down.pk}/connect"
    assert rows["Kênh bị chặn"]["level"] == "bad"
    assert rows["Kênh bị chặn"]["since"].startswith("2026-12-07")
    assert "kicked" in rows["Kênh bị chặn"]["problem"]
    # Nobody wrote to it: quiet is not a fault (chủ, 30/12).
    assert rows["Kênh im"]["level"] == "ok" and rows["Kênh im"]["fix"] == ""
    assert rows["Kênh im"]["headline"] == "Hoạt động · Bình thường"
    assert data["channels"]["level"] == "bad" and data["level"] == "bad"
    assert stopped.pk and quiet.pk


@override_settings(ZALO_PERSONAL_UNOFFICIAL_ENABLED=True)
def test_health_finds_a_personal_account_that_lost_its_zalo_session(monkeypatch):
    """The case of 07/12: the channel says "active" but no listener runs in the sidecar."""
    try:
        from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
    except ImportError:  # pragma: no cover - personal package removed
        pytest.skip("personal Zalo package not installed")
    owner = UserFactory(role="owner")
    channel = ChannelFactory(
        tenant=owner.tenant,
        channel_type="zalo_personal",
        name="Zalo phụ",
        connected_at=timezone.now(),
    )
    type(channel).objects.filter(pk=channel.pk).update(status="active")
    FakePersonalAdapter.live.discard(channel.pk)
    monkeypatch.setattr(
        health, "sidecar", lambda: {"level": "ok", "reachable": True, "sessions": 0, "active": True}
    )

    row = auth_client(owner).get("/api/ops/health/").json()["channels"]["items"][0]

    assert row["session_live"] is False
    assert row["level"] == "bad" and row["down_reason"] == "session_lost"
    assert "quét lại mã QR" in row["fix"]
    FakePersonalAdapter.live.add(channel.pk)
    cache.clear()  # the probe result is cached for a few seconds (health.py)
    row = auth_client(owner).get("/api/ops/health/").json()["channels"]["items"][0]
    assert row["session_live"] is True and row["down_reason"] is None


def test_health_counts_failed_ai_runs_of_the_last_day_only():
    owner = UserFactory(role="owner")
    conv = ConversationFactory(contact=ContactFactory(channel=ChannelFactory(tenant=owner.tenant)))
    for _ in range(2):
        AIReplyLog.objects.create(
            tenant=owner.tenant,
            conversation=conv,
            inbound_message=MessageFactory(conversation=conv),
            outcome="failed",
            reasons=["internal_error"],
            error="boom",
        )
    old = AIReplyLog.objects.create(
        tenant=owner.tenant,
        conversation=conv,
        inbound_message=MessageFactory(conversation=conv),
        outcome="failed",
    )
    AIReplyLog.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=2))

    fails = auth_client(owner).get("/api/ops/health/").json()["failures"]

    assert fails["failed"] == 2 and fails["level"] == "warn"
    assert fails["items"][0]["error"] == "Lỗi nội bộ khi xử lý tin"
    assert fails["items"][0]["conversation_id"] == conv.pk


def test_health_shows_last_backup_and_hides_machine_details_from_tenants():
    owner = UserFactory(role="owner")
    call_command("ops_beat", "backup", "--detail", "file=backup_x.sql", "--detail", "where=Drive")
    data = auth_client(owner).get("/api/ops/health/").json()
    assert data["backup"]["level"] == "ok" and data["backup"]["hours"] < 1
    assert "detail" not in data["backup"] and "node" not in data["machines"]

    staff = UserFactory(role="owner", is_staff=True)
    data = auth_client(staff).get("/api/ops/health/").json()
    assert data["backup"]["detail"] == {"file": "backup_x.sql", "where": "Drive"}
    assert data["machines"]["cluster"] is False and "dự phòng" in data["machines"]["standby_note"]


def test_old_or_failed_backup_turns_red():
    SystemHeartbeat.objects.create(name="backup", at=timezone.now() - timedelta(days=4))
    assert health.backup()["level"] == "bad"
    SystemHeartbeat.objects.filter(name="backup").update(at=timezone.now() - timedelta(hours=30))
    assert health.backup()["level"] == "warn"
    SystemHeartbeat.objects.filter(name="backup").update(at=timezone.now(), ok=False)
    assert health.backup()["level"] == "bad"
    SystemHeartbeat.objects.all().delete()
    assert health.backup()["level"] == "warn" and health.backup()["at"] is None


def test_health_page_is_for_admins_and_platform_page_for_staff_only():
    tenant = TenantFactory()
    assert (
        auth_client(UserFactory(tenant=tenant, role="staff")).get("/api/ops/health/").status_code
        == 403
    )
    assert (
        auth_client(UserFactory(tenant=tenant, role="admin")).get("/api/ops/health/").status_code
        == 200
    )
    assert (
        auth_client(UserFactory(tenant=tenant, role="owner")).get("/api/ops/platform/").status_code
        == 403
    )
    staff = UserFactory(tenant=tenant, role="owner", is_staff=True)
    ChannelFactory(tenant=tenant, status="disconnected", name="Kênh hỏng")
    data = auth_client(staff).get("/api/ops/platform/").json()
    assert data["tenants"][0]["channels_down"][0]["name"] == "Kênh hỏng"


def test_health_never_shows_another_tenants_channels_or_failures():
    owner_a = UserFactory(role="owner")
    owner_b = UserFactory(role="owner")
    channel_b = ChannelFactory(tenant=owner_b.tenant, status="restricted", name="Kênh của B")
    conv_b = ConversationFactory(contact=ContactFactory(channel=channel_b))
    AIReplyLog.objects.create(
        tenant=owner_b.tenant,
        conversation=conv_b,
        inbound_message=MessageFactory(conversation=conv_b),
        outcome="failed",
    )
    UrgentAlert.objects.create(tenant=owner_b.tenant, kind="hot_lead", key="x", title="Của B")

    data = auth_client(owner_a).get("/api/ops/health/").json()

    assert data["channels"]["items"] == []
    assert data["failures"]["failed"] == 0
    assert data["alerts"] == []
    assert auth_client(owner_a).get("/api/ops/alerts/").json()["results"] == []


# --- Urgent alerts ---------------------------------------------------------------------------


def test_escalation_sends_one_zalo_alert_and_a_browser_event(
    sent, django_capture_on_commit_callbacks
):
    owner, sender = _owner_with_alert_target()
    conv = ConversationFactory(contact=ContactFactory(channel=sender, display_name="Chị Lan"))
    with django_capture_on_commit_callbacks(execute=True):
        approval = ApprovalFactory(
            message=MessageFactory(conversation=conv),
            conversation=conv,
            contact=conv.contact,
            kind=ApprovalQueue.Kind.ESCALATION,
        )
    with django_capture_on_commit_callbacks(execute=True):
        approval.save()  # an update is not a new alert

    alert = UrgentAlert.objects.get(tenant=owner.tenant)
    assert alert.kind == "human_needed" and alert.title == "Chị Lan cần người xử lý"
    assert alert.href == "#/work?tab=human" and alert.zalo_status == "zalo:ok"
    assert len(sent) == 1 and sent[0][:2] == (sender.pk, "owner-zalo")
    assert "Chị Lan cần người xử lý" in sent[0][2]


def test_hot_lead_alert_once_per_conversation(sent, django_capture_on_commit_callbacks):
    owner, sender = _owner_with_alert_target()
    conv = ConversationFactory(contact=ContactFactory(channel=sender))
    conv.is_hot_lead, conv.hot_lead_keyword = True, "cần gấp"
    with django_capture_on_commit_callbacks(execute=True):
        conv.save(update_fields=["is_hot_lead", "hot_lead_keyword"])
    with django_capture_on_commit_callbacks(execute=True):
        conv.save(update_fields=["is_hot_lead", "hot_lead_keyword"])
    alerts = list(UrgentAlert.objects.filter(tenant=owner.tenant))
    assert len(alerts) == 1 and "cần gấp" in alerts[0].body
    assert alerts[0].href == f"#/conversations/{conv.pk}" and len(sent) == 1


def test_channel_going_down_alerts_but_a_new_channel_does_not(
    sent, django_capture_on_commit_callbacks
):
    owner, sender = _owner_with_alert_target()
    with django_capture_on_commit_callbacks(execute=True):
        fresh = ChannelFactory(tenant=owner.tenant, name="Mới tạo")  # starts "disconnected"
        oa = ChannelFactory(tenant=owner.tenant, status="active", name="OA shop")
    assert not UrgentAlert.objects.exists()
    oa.status = "restricted"
    with django_capture_on_commit_callbacks(execute=True):
        oa.save()
    alert = UrgentAlert.objects.get()
    assert alert.kind == "channel_down" and "OA shop" in alert.title and alert.href == "#/health"
    assert fresh.pk


def test_switched_off_kind_and_daily_cap(sent, django_capture_on_commit_callbacks):
    owner, sender = _owner_with_alert_target(on_hot_lead=False, daily_zalo_cap=1)
    conv = ConversationFactory(contact=ContactFactory(channel=sender))
    conv.is_hot_lead = True
    with django_capture_on_commit_callbacks(execute=True):
        conv.save(update_fields=["is_hot_lead"])
    assert not UrgentAlert.objects.exists()  # hot-lead alerts are off

    client = auth_client(owner)
    # The test alert's de-duplication key counts whole seconds, so two posts that happen to
    # straddle a second boundary used to make this test fail at random: freeze the clock
    # instead of racing it.
    frozen = timezone.now()
    with mock.patch("django.utils.timezone.now", return_value=frozen):
        with django_capture_on_commit_callbacks(execute=True):
            assert client.post("/api/ops/alerts/test/").status_code == 200
        with django_capture_on_commit_callbacks(execute=True):
            client.post("/api/ops/alerts/test/")  # same second: same key, skipped
    UrgentAlert.objects.update(key="older")
    with django_capture_on_commit_callbacks(execute=True):
        client.post("/api/ops/alerts/test/")
    statuses = sorted(UrgentAlert.objects.values_list("zalo_status", flat=True))
    assert statuses == ["zalo:daily_cap", "zalo:ok"] and len(sent) == 1


def test_alerts_fall_back_to_the_crs_lead_notice_target(sent, django_capture_on_commit_callbacks):
    owner = UserFactory(role="owner")
    sender = ChannelFactory(tenant=owner.tenant, status="active")
    CRSSettings.objects.create(
        tenant=owner.tenant, notify_channel=sender, notify_zalo_user_id="from-crs"
    )
    data = auth_client(owner).get("/api/ops/alerts/settings/").json()
    assert data["target"]["configured"] and data["target"]["from_crs"]
    with django_capture_on_commit_callbacks(execute=True):
        auth_client(owner).post("/api/ops/alerts/test/")
    assert sent[0][:2] == (sender.pk, "from-crs")


def test_no_zalo_target_still_records_the_alert(django_capture_on_commit_callbacks):
    owner = UserFactory(role="owner")
    with django_capture_on_commit_callbacks(execute=True):
        auth_client(owner).post("/api/ops/alerts/test/")
    assert UrgentAlert.objects.get().zalo_status == "zalo:not_configured"


def test_alert_settings_reject_another_tenants_channel():
    owner = UserFactory(role="owner")
    foreign = ChannelFactory(status="active")
    response = auth_client(owner).patch(
        "/api/ops/alerts/settings/", {"notify_channel": foreign.pk}, format="json"
    )
    assert response.status_code == 400
    admin = UserFactory(tenant=owner.tenant, role="admin")
    assert (
        auth_client(admin)
        .patch("/api/ops/alerts/settings/", {"on_hot_lead": False}, format="json")
        .status_code
        == 403
    )
    ok = auth_client(owner).patch(
        "/api/ops/alerts/settings/", {"on_hot_lead": False, "daily_zalo_cap": 5}, format="json"
    )
    assert ok.status_code == 200 and ok.json()["on_hot_lead"] is False


def test_watch_channels_raises_once_for_connected_channels_only(
    sent, django_capture_on_commit_callbacks
):
    owner, _ = _owner_with_alert_target()
    ChannelFactory(tenant=owner.tenant, status="disconnected", name="Chưa từng kết nối")
    ChannelFactory(
        tenant=owner.tenant, status="disconnected", name="Rớt", connected_at=timezone.now()
    )
    with django_capture_on_commit_callbacks(execute=True):
        watch_channels()
    with django_capture_on_commit_callbacks(execute=True):
        watch_channels()
    titles = list(UrgentAlert.objects.values_list("title", flat=True))
    assert len(titles) == 1 and "Rớt" in titles[0]


def test_alert_list_pages_and_filters():
    owner = UserFactory(role="owner")
    for i in range(23):
        UrgentAlert.objects.create(tenant=owner.tenant, kind="hot_lead", key=f"k{i}", title="t")
    UrgentAlert.objects.create(tenant=owner.tenant, kind="channel_down", key="c", title="down")
    client = auth_client(owner)
    first = client.get("/api/ops/alerts/").json()
    assert len(first["results"]) == 20 and first["next"]
    assert len(client.get(first["next"]).json()["results"]) == 4
    only = client.get("/api/ops/alerts/?kind=channel_down").json()["results"]
    assert [a["title"] for a in only] == ["down"]


# --- Plan quota --------------------------------------------------------------------------------


def test_quota_nudges_at_80_percent():
    owner = UserFactory(role="owner")  # Base: 2 channels, 5 users
    client = auth_client(owner)
    data = client.get("/api/ops/quota/").json()
    assert data["tier_name"] == "Base" and data["nudge"] is False
    ChannelFactory(tenant=owner.tenant)
    ChannelFactory(tenant=owner.tenant)
    data = client.get("/api/ops/quota/").json()
    channels = next(i for i in data["items"] if i["key"] == "channels")
    assert channels == {**channels, "used": 2, "limit": 2, "pct": 100, "level": "bad"}
    assert data["nudge"] and data["upgrade_to"] == "pro" and "Pro" in data["nudge_text"]


def test_enterprise_gets_no_upgrade_nudge():
    owner = UserFactory(role="owner")
    owner.tenant.subscription_tier = "enterprise"
    owner.tenant.settings = {"limits": {"max_channels": 1}}
    owner.tenant.save()
    ChannelFactory(tenant=owner.tenant)
    data = auth_client(owner).get("/api/ops/quota/").json()
    assert data["nudge"] is False and data["upgrade_to"] is None
    groups = next(i for i in data["items"] if i["key"] == "groups")
    assert groups["limit"] is None and groups["pct"] is None


# --- 5-step setup + industry templates ------------------------------------------------------


def test_template_fills_only_empty_fields_and_never_prices():
    owner = UserFactory(role="owner")
    OwnerProfile.objects.create(tenant=owner.tenant, occupation="Trung tâm tiếng Anh ABC")
    client = auth_client(owner)

    result = client.post("/api/ops/onboarding/template/", {"industry": "dao_tao"}, format="json")

    assert result.status_code == 200
    body = result.json()
    assert "occupation" in body["kept"] and "expertise_areas" in body["applied"]
    profile = OwnerProfile.objects.get(tenant=owner.tenant)
    assert profile.occupation == "Trung tâm tiếng Anh ABC"
    assert "Tư vấn chọn khóa học" in profile.expertise_areas
    assert profile.custom_knowledge == ""  # the outline is a guide, never saved as knowledge
    style = CommunicationStyle.objects.get(tenant=owner.tenant)
    assert style.formality_level == 6 and "customer" in style.tone_by_relationship
    assert body["state"]["steps"][0]["done"] is True and body["state"]["industry"] == "dao_tao"
    from apps.ops.templates_industry import TEMPLATES

    money = re.compile(r"\d[\d.,]*\s*(đ|k\b|tr\b|triệu|nghìn|vnd)", re.IGNORECASE)
    assert not money.search(str(TEMPLATES))


def test_template_overwrite_and_validation():
    owner = UserFactory(role="owner")
    OwnerProfile.objects.create(tenant=owner.tenant, occupation="Cũ")
    client = auth_client(owner)
    assert (
        client.post("/api/ops/onboarding/template/", {"industry": "xyz"}, format="json").status_code
        == 400
    )
    client.post(
        "/api/ops/onboarding/template/", {"industry": "spa", "overwrite": True}, format="json"
    )
    assert OwnerProfile.objects.get(tenant=owner.tenant).occupation == "Dịch vụ spa và làm đẹp"
    admin = UserFactory(tenant=owner.tenant, role="admin")
    assert (
        auth_client(admin)
        .post("/api/ops/onboarding/template/", {"industry": "bds"}, format="json")
        .status_code
        == 403
    )


def test_onboarding_has_five_steps_and_marks():
    owner = UserFactory(role="owner")
    client = auth_client(owner)
    state = client.get("/api/ops/onboarding/").json()
    assert [s["id"] for s in state["steps"]] == ["industry", "profile", "channel", "alerts", "try"]
    assert state["done"] == 0 and len(state["templates"]) == 3
    OwnerProfile.objects.create(tenant=owner.tenant, owner_name="Sơn", occupation="Đào tạo AI")
    ChannelFactory(tenant=owner.tenant, status="active")
    client.post("/api/ops/onboarding/", {"mark": "alerts"}, format="json")
    state = client.post("/api/ops/onboarding/", {"mark": "tried"}, format="json").json()
    assert state["done"] == 4 and not state["all_done"]
    state = client.post("/api/ops/onboarding/", {"mark": "dismissed"}, format="json").json()
    assert state["dismissed"] is True
    state = client.post("/api/ops/onboarding/", {"mark": "reopen"}, format="json").json()
    assert state["dismissed"] is False
    viewer = UserFactory(tenant=owner.tenant, role="viewer")
    assert (
        auth_client(viewer)
        .post("/api/ops/onboarding/", {"mark": "tried"}, format="json")
        .status_code
        == 403
    )


def test_onboarding_state_is_per_tenant():
    owner_a = UserFactory(role="owner")
    owner_b = UserFactory(role="owner")
    auth_client(owner_b).post("/api/ops/onboarding/template/", {"industry": "bds"}, format="json")
    state_a = auth_client(owner_a).get("/api/ops/onboarding/").json()
    assert state_a["industry"] == "" and state_a["steps"][0]["done"] is False
    assert not OwnerProfile.objects.filter(tenant=owner_a.tenant).exclude(occupation="").exists()


def test_ops_beat_command_records_failures():
    call_command("ops_beat", "backup", "--failed", "--detail", "error=disk full")
    beat = SystemHeartbeat.objects.get(name="backup")
    assert beat.ok is False and beat.detail == {"error": "disk full"}
    with pytest.raises(CommandError):
        call_command("ops_beat", "backup", "--detail", "novalue")


# --- Tenant monitor (Đợt 4) -------------------------------------------------------


def test_tenant_monitor_requires_staff():
    tenant = TenantFactory()
    assert (
        auth_client(UserFactory(tenant=tenant, role="owner")).get("/api/ops/tenants/").status_code
        == 403
    )
    staff = UserFactory(tenant=tenant, role="owner", is_staff=True)
    data = auth_client(staff).get("/api/ops/tenants/").json()
    assert "summary" in data
    assert "results" in data
    assert data["summary"]["total"] >= 1


def test_tenant_monitor_shows_level_and_usage():
    t1 = TenantFactory(name="Normal Corp")
    UserFactory(tenant=t1, role="owner")
    ChannelFactory(tenant=t1, status="active")
    t2 = TenantFactory(name="Down Corp")
    UserFactory(tenant=t2, role="owner")
    ChannelFactory(tenant=t2, status="disconnected")

    staff = UserFactory(role="owner", is_staff=True)
    data = auth_client(staff).get("/api/ops/tenants/").json()

    by_name = {r["name"]: r for r in data["results"]}
    assert by_name["Down Corp"]["level"] in ("bad", "warn", "idle")
    assert by_name["Normal Corp"]["usage"]["channels"] >= 1
    assert "channels" in by_name["Normal Corp"]["limits"]


def test_tenant_monitor_sorts_bad_first():
    TenantFactory(name="AAA Good", is_active=True)
    bad = TenantFactory(name="ZZZ Bad", is_active=True)
    ChannelFactory(tenant=bad, status="disconnected", name="broken")

    staff = UserFactory(role="owner", is_staff=True)
    data = auth_client(staff).get("/api/ops/tenants/").json()
    names = [r["name"] for r in data["results"]]
    # "ZZZ Bad" with a disconnected channel should come before "AAA Good"
    assert names.index("ZZZ Bad") < names.index("AAA Good")
