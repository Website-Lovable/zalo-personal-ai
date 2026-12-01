"""KPI page (bộ não V4.4 mục 11-12), incl. the mandatory tests of mục 12.8."""

import ast
import pathlib
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.kpi import services
from apps.kpi.models import KPISetting
from apps.permissions.models import ApprovalQueue
from common.models import AuditLog
from conftest import auth_client
from tests.factories import (
    ApprovalFactory,
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    MessageFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db
URL = "/api/kpi/"
APPS = pathlib.Path(__file__).resolve().parents[2]


def _conv(channel, *, reply=False, customer_again=False, manual=False, hot=False):
    conv = ConversationFactory(contact=ContactFactory(channel=channel))
    MessageFactory(conversation=conv, direction="inbound")
    if reply:
        MessageFactory(conversation=conv, direction="outbound", is_ai_generated=not manual)
    if customer_again:
        MessageFactory(conversation=conv, direction="inbound")
    if hot:
        conv.is_hot_lead = True
        conv.hot_lead_at = timezone.now()
        conv.save()
    return conv


def _enable(tenant, minutes_ago=5):
    setting = services.get_setting(tenant)
    services.set_enabled(setting, True)
    start = (timezone.now() - timedelta(minutes=minutes_ago)).isoformat()
    setting.periods = [{"start": start, "end": None}]
    setting.save()
    return setting


def _row(data, key):
    return next(r for r in data["kpis"] if r["key"] == key)


# --- defaults, switch, permissions ------------------------------------------------------
def test_off_by_default_and_hides_numbers(client_a):
    data = client_a.get(URL).json()
    assert data["enabled"] is False
    assert "kpis" not in data and "sample" not in data
    assert data["thresholds_approved"] is False
    assert data["thresholds"]["incident_rate"] == pytest.approx(0.02)


def test_owner_only(tenant_a, admin_a, viewer_a):
    for user in (admin_a, viewer_a):
        client = auth_client(user)
        assert client.get(URL).status_code == 403
        assert client.patch(URL, {"enabled": True}, format="json").status_code == 403
        assert client.get(URL + "report/").status_code == 403


def test_enable_records_period_and_audit(client_a, tenant_a):
    data = client_a.patch(URL, {"enabled": True}, format="json").json()
    assert data["enabled"] is True
    setting = KPISetting.objects.get(tenant=tenant_a)
    assert len(setting.periods) == 1 and setting.periods[0]["end"] is None
    assert AuditLog.objects.filter(tenant=tenant_a, action="kpi.enabled").exists()
    client_a.patch(URL, {"enabled": False}, format="json")
    setting.refresh_from_db()
    assert setting.periods[0]["end"] is not None and not setting.enabled
    assert AuditLog.objects.filter(tenant=tenant_a, action="kpi.disabled").exists()


def test_switching_off_keeps_data(client_a, tenant_a):
    channel = ChannelFactory(tenant=tenant_a)
    _enable(tenant_a)
    _conv(channel)
    assert client_a.get(URL).json()["sample"]["A"]["total"] == 1
    client_a.patch(URL, {"enabled": False}, format="json")
    assert "sample" not in client_a.get(URL).json()
    client_a.patch(URL, {"enabled": True}, format="json")
    assert client_a.get(URL).json()["sample"]["A"]["total"] == 1


def test_no_backfill_of_data_before_switch_on(client_a, tenant_a):
    channel = ChannelFactory(tenant=tenant_a)
    _conv(channel, reply=True)  # before tracking
    client_a.patch(URL, {"enabled": True}, format="json")
    data = client_a.get(URL).json()
    assert data["sample"]["A"]["total"] == 0


# --- labels -----------------------------------------------------------------------------
def test_empty_data_all_insufficient(client_a, tenant_a):
    client_a.patch(URL, {"enabled": True}, format="json")
    data = client_a.get(URL).json()
    assert len(data["kpis"]) == 6
    assert {r["status"] for r in data["kpis"]} == {"insufficient"}
    assert len(data["trend"]) == 4
    assert data["enough_sample"] is False


def test_under_50_per_group_is_always_insufficient(tenant_a):
    a, b = ChannelFactory(tenant=tenant_a), ChannelFactory(tenant=tenant_a)
    setting = _enable(tenant_a)
    services.set_channel_groups(setting, {str(b.id): "B"})
    for _ in range(60):
        _conv(a, reply=True, customer_again=True)
    for _ in range(49):
        _conv(b, reply=True, manual=True)
    data = services.dashboard(setting)
    assert data["sample"]["A"]["total"] == 60 and data["sample"]["B"]["total"] == 49
    assert {r["status"] for r in data["kpis"]} == {"insufficient"}


def test_met_and_not_met_with_enough_sample(tenant_a):
    a, b = ChannelFactory(tenant=tenant_a), ChannelFactory(tenant=tenant_a)
    setting = _enable(tenant_a)
    services.set_channel_groups(setting, {str(a.id): "A", str(b.id): "B"})
    # Group A: AI replies, 40/50 customers write back, 10 hot leads.
    for i in range(50):
        _conv(a, reply=True, customer_again=i < 40, hot=i < 10)
    # Group B: people reply by hand, 30/50 write back, 5 hot leads.
    for i in range(50):
        _conv(b, reply=True, manual=True, customer_again=i < 30, hot=i < 5)
    # Drafts in group A: 4 reviewed, 2 modified -> 50% edit rate (> 30%).
    conv_a = ConversationFactory(contact=ContactFactory(channel=a))
    for status in ("approved", "modified", "modified", "rejected"):
        ApprovalFactory(
            message=MessageFactory(conversation=conv_a),
            conversation=conv_a,
            status=status,
            reviewed_at=timezone.now(),
        )
    data = services.dashboard(setting)
    assert data["enough_sample"] is True
    reply = _row(data, "reply_rate")
    assert reply["value_a"] == pytest.approx(0.8) and reply["value_b"] == pytest.approx(0.6)
    assert reply["status"] == "met"
    assert _row(data, "qualified_lead_rate")["status"] == "met"
    edit = _row(data, "draft_edit_rate")
    assert edit["value_a"] == pytest.approx(0.5) and edit["status"] == "not_met"
    saved = _row(data, "owner_time_saved")
    # A: 4 reviews / 51 conversations; B: 50 manual sends / 50 conversations.
    assert saved["value_a"] == pytest.approx(1 - (4 / 51) / 1.0)
    assert saved["status"] == "met"
    # No data source yet -> insufficient even with enough sample.
    assert _row(data, "csat")["status"] == "insufficient"
    assert _row(data, "incident_rate")["status"] == "insufficient"


def test_ratio_of_b_not_met(tenant_a):
    a, b = ChannelFactory(tenant=tenant_a), ChannelFactory(tenant=tenant_a)
    setting = _enable(tenant_a)
    services.set_channel_groups(setting, {str(b.id): "B"})
    for i in range(50):
        _conv(a, reply=True, customer_again=i < 20)
        _conv(b, reply=True, manual=True, customer_again=i < 40)
    assert _row(services.dashboard(setting), "reply_rate")["status"] == "not_met"


# --- thresholds -------------------------------------------------------------------------
def test_threshold_change_is_logged(client_a, tenant_a, owner_a):
    data = client_a.patch(URL, {"thresholds": {"draft_edit_rate": 0.25}}, format="json").json()
    assert data["thresholds"]["draft_edit_rate"] == pytest.approx(0.25)
    log = AuditLog.objects.get(tenant=tenant_a, action="kpi.threshold_changed")
    assert log.user == owner_a
    assert log.changes == {"draft_edit_rate": {"from": 0.3, "to": 0.25}}
    # Same value again: nothing new logged.
    client_a.patch(URL, {"thresholds": {"draft_edit_rate": 0.25}}, format="json")
    assert AuditLog.objects.filter(action="kpi.threshold_changed").count() == 1


def test_threshold_validation(client_a):
    assert client_a.patch(URL, {"thresholds": {"nope": 1}}, format="json").status_code == 400
    assert client_a.patch(URL, {"thresholds": {"csat": 9}}, format="json").status_code == 400
    assert client_a.patch(URL, {"thresholds": {"csat": "x"}}, format="json").status_code == 400
    assert client_a.patch(URL, {"thresholds": [1]}, format="json").status_code == 400


def test_approve_thresholds(client_a, tenant_a):
    data = client_a.patch(URL, {"thresholds_approved": True}, format="json").json()
    assert data["thresholds_approved"] is True
    assert AuditLog.objects.filter(tenant=tenant_a, action="kpi.thresholds_approved").exists()


def test_channel_groups_scoped_to_tenant(client_a, tenant_a, tenant_b):
    mine = ChannelFactory(tenant=tenant_a)
    other = ChannelFactory(tenant=tenant_b)
    ok = client_a.patch(URL, {"channel_groups": {str(mine.id): "B"}}, format="json")
    assert ok.status_code == 200
    assert next(c for c in ok.json()["channels"] if c["id"] == mine.id)["group"] == "B"
    bad = client_a.patch(URL, {"channel_groups": {str(other.id): "B"}}, format="json")
    assert bad.status_code == 400
    assert (
        client_a.patch(URL, {"channel_groups": {str(mine.id): "C"}}, format="json").status_code
        == 400
    )
    assert client_a.patch(URL, {"channel_groups": {"x": "A"}}, format="json").status_code == 400


# --- tenant isolation, weeks, report ---------------------------------------------------
def test_no_cross_tenant_numbers(client_a, client_b, tenant_a, tenant_b):
    _enable(tenant_a)
    _enable(tenant_b)
    channel_b = ChannelFactory(tenant=tenant_b)
    for _ in range(3):
        _conv(channel_b, reply=True)
    assert client_a.get(URL).json()["sample"]["A"]["total"] == 0
    assert client_b.get(URL).json()["sample"]["A"]["total"] == 3


def test_week_param_and_report(client_a, tenant_a):
    setting = _enable(tenant_a)
    setting.periods = [{"start": (timezone.now() - timedelta(days=20)).isoformat(), "end": None}]
    setting.save()
    data = client_a.get(URL).json()
    assert len(data["weeks"]) >= 3
    older = data["weeks"][-1]
    assert client_a.get(URL + "?week=" + older).json()["week_start"] == older
    assert client_a.get(URL + "?week=bad").status_code == 400
    future = (timezone.localdate() + timedelta(days=30)).isoformat()
    assert client_a.get(URL + "?week=" + future).json()["week_start"] == data["weeks"][0]
    report = client_a.get(URL + "report/?week=" + older).json()
    assert report["tenant"] == tenant_a.name and len(report["kpis"]) == 6
    assert report["week_start"] == older


def test_report_needs_tracking_on(client_a):
    assert client_a.get(URL + "report/").status_code == 400


def test_page_never_returns_message_content(client_a, tenant_a):
    channel = ChannelFactory(tenant=tenant_a)
    _enable(tenant_a)
    conv = ConversationFactory(contact=ContactFactory(channel=channel))
    MessageFactory(conversation=conv, content="BÍ MẬT KHÁCH HÀNG 123")
    body = client_a.get(URL).content.decode()
    assert "BÍ MẬT" not in body
    report = client_a.get(URL + "report/").content.decode()
    assert "BÍ MẬT" not in report


# --- mục 12.8: KPI never changes AI behaviour, never reaches the kill switch ----------
def _run_ai_on_samples(tenant, llm):
    """Run the AI pipeline on a fixed set of sample conversations, return what it did."""
    from apps.ai_engine import pipeline
    from apps.channels.providers.mock import MockChannelProvider

    MockChannelProvider.reset()
    channel = ChannelFactory(tenant=tenant, status="active", mode="auto")
    results = []
    samples = [
        ("auto_reply", "Chào anh, dạo này khỏe không?"),
        ("auto_reply", "Giá gói Pro bao nhiêu vậy anh?"),
        ("need_approval", "Mai anh rảnh không?"),
        ("auto_reply", "Cảm ơn anh nhiều nhé"),
    ]
    for permission, text in samples:
        contact = ContactFactory(channel=channel, reply_permission=permission)
        conv = ConversationFactory(contact=contact)
        message = MessageFactory(conversation=conv, content=text)
        run = pipeline.process_inbound_message(message.pk)
        results.append((run.outcome, run.decision, run.draft, sorted(run.reasons)))
    results.append([text for _, _, text in MockChannelProvider.sent])
    return results


def test_toggling_kpi_does_not_change_ai_replies(llm, tenant_a):
    off = _run_ai_on_samples(tenant_a, llm)
    setting = services.get_setting(tenant_a)
    services.set_enabled(setting, True)
    on = _run_ai_on_samples(tenant_a, llm)
    services.set_enabled(setting, False)
    off_again = _run_ai_on_samples(tenant_a, llm)
    assert off == on == off_again
    assert off[0][0] == "sent"  # sanity: the AI really replied


def test_not_met_label_keeps_engine_running(llm, tenant_a):
    from apps.ai_engine.models import AIControl

    a, b = ChannelFactory(tenant=tenant_a), ChannelFactory(tenant=tenant_a)
    setting = _enable(tenant_a)
    services.set_channel_groups(setting, {str(b.id): "B"})
    for _ in range(50):
        _conv(a, reply=True, customer_again=False)
        _conv(b, reply=True, manual=True, customer_again=True)
    data = services.dashboard(setting)
    assert _row(data, "reply_rate")["status"] == "not_met"
    assert AIControl.for_tenant(tenant_a).emergency_stop is False
    assert _run_ai_on_samples(tenant_a, llm)[0][0] == "sent"


def _imports(path: pathlib.Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module or "")
    return names


def test_no_code_path_from_kpi_to_kill_switch():
    kpi_dir = APPS / "kpi"
    for path in kpi_dir.rglob("*.py"):
        if "tests" in path.parts or "migrations" in path.parts:
            continue
        source = path.read_text(encoding="utf-8")
        for forbidden in ("emergency_stop", "AIControl", "ai_engine", "ai/emergency", "resume"):
            assert forbidden not in source, f"{path.name} mentions {forbidden}"
        assert not any(m.startswith("apps.ai_engine") for m in _imports(path))


def test_ai_engine_and_channels_never_import_kpi():
    for app in ("ai_engine", "channels", "conversations", "permissions", "memory"):
        for path in (APPS / app).rglob("*.py"):
            if "tests" in path.parts:
                continue
            assert not any(m.startswith("apps.kpi") for m in _imports(path)), path


def test_status_values_are_only_three():
    setting = KPISetting(tenant=UserFactory().tenant)
    setting.save()
    data = services.compute_week(setting, services.week_start(timezone.localdate()))
    assert {r["status"] for r in data["kpis"]} <= {"met", "not_met", "insufficient"}


def test_threshold_text_and_tracked_weeks_without_periods():
    setting = KPISetting(tenant=UserFactory().tenant)
    setting.save()
    assert services.tracked_weeks(setting) == [
        services.week_start(timezone.localdate()).isoformat()
    ]
    rows = {r["key"]: r for r in services.compute_week(setting, timezone.localdate())["kpis"]}
    assert rows["csat"]["threshold_text"] == "≥ 4"
    assert rows["incident_rate"]["threshold_text"] == "≤ 2% (S1 = 0)"


def test_unused_approval_kind_escalation_not_counted(tenant_a):
    channel = ChannelFactory(tenant=tenant_a)
    setting = _enable(tenant_a)
    conv = ConversationFactory(contact=ContactFactory(channel=channel))
    ApprovalFactory(
        message=MessageFactory(conversation=conv),
        conversation=conv,
        kind=ApprovalQueue.Kind.ESCALATION,
        status="modified",
        reviewed_at=timezone.now(),
    )
    assert _row(services.dashboard(setting), "draft_edit_rate")["value_a"] is None
