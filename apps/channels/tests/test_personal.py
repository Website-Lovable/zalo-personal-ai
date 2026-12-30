"""Phase 2b: personal Zalo channel (isolated provider, guard, kill switch, auto-stop)."""

import json
import time
from datetime import timedelta

import httpx
import pytest
from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.db import connection
from django.test import override_settings
from django.utils import timezone

from apps.channels.identity import running_elsewhere
from apps.channels.models import Channel, ChannelRiskAcknowledgement
from apps.channels.providers import get_provider
from apps.channels.providers.http import use_transport
from apps.channels.providers.personal_unofficial import control
from apps.channels.providers.personal_unofficial.adapter import (
    LoginState,
    RestrictionDetected,
    SidecarAdapter,
    SidecarError,
)
from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
from apps.channels.providers.personal_unofficial.limits import (
    Limits,
    check_send,
    human_delay_seconds,
    in_window,
    parse_window,
)
from apps.channels.providers.personal_unofficial.provider import sign
from apps.channels.providers.personal_unofficial.tasks import (
    ensure_personal_session,
    ensure_personal_sessions,
)
from apps.conversations.models import Message
from apps.conversations.services import ReplyNotAllowed, SendFailed, dispatch_reply
from apps.ops import health
from common.exceptions import FeatureDisabledError
from common.models import AuditLog
from conftest import auth_client
from tests.factories import (
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    MessageFactory,
)

SECRET = "test-sidecar-secret"  # matches config/settings/test.py

ENABLED = override_settings(
    ZALO_PERSONAL_UNOFFICIAL_ENABLED=True,
    ZALO_PERSONAL_SEND_WINDOW="00:00-00:00",
)


@pytest.fixture(autouse=True)
def _reset_fake():
    FakePersonalAdapter.reset()
    yield
    FakePersonalAdapter.reset()


@pytest.fixture
def enabled():
    with ENABLED:
        yield


def acknowledge(channel, user):
    return ChannelRiskAcknowledgement.objects.create(
        tenant=channel.tenant,
        channel=channel,
        acknowledged_by=user,
        full_name="Nguyễn Văn Chủ",
        statement_text="...",
    )


@pytest.fixture
def personal(tenant_a, owner_a):
    channel = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal", name="Zalo của chủ")
    acknowledge(channel, owner_a)
    return channel


@pytest.fixture
def live(personal):
    """Logged-in, active, auto-mode channel."""
    personal.status = Channel.Status.ACTIVE
    personal.session_data = "fake-session"
    personal.config = {"zalo_account_id": "fake-zalo-account-1"}
    personal.mode = "auto"
    personal.save()
    return personal


def inbound(conversation, minutes_ago=1.0):
    message = MessageFactory(conversation=conversation, direction="inbound")
    Message.objects.filter(pk=message.pk).update(
        created_at=timezone.now() - timedelta(minutes=minutes_ago)
    )
    return message


def app_sent(conversation, minutes_ago=0.5, n=1):
    """AI sends ``minutes_ago`` back, but never before local midnight: the day cap restarts at
    00:00 Vietnam time, so a send "5 minutes ago" at 00:02 would fall into yesterday."""
    now = timezone.now()
    midnight = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    sent_at = max(now - timedelta(minutes=minutes_ago), midnight)
    for _ in range(n):
        message = MessageFactory(
            conversation=conversation,
            direction="outbound",
            idempotency_key=f"out-test-{time.monotonic_ns()}",
        )
        Message.objects.filter(pk=message.pk).update(created_at=sent_at)


@pytest.fixture
def conversation(live):
    contact = ContactFactory(channel=live, zalo_user_id="zuid-khach-1")
    conv = ConversationFactory(contact=contact)
    inbound(conv)
    return conv


# --- Flag and isolation -----------------------------------------------------------------


def test_everything_refused_while_flag_off(client_a, personal):
    with pytest.raises(FeatureDisabledError):
        get_provider(personal)
    assert client_a.post(f"/api/personal-channels/{personal.pk}/login/start/").status_code == 404
    response = client_a.post(f"/webhooks/zalo-personal/{personal.webhook_key}/", {}, "json")
    assert response.status_code == 404
    # The emergency stop always works, even with the flag off.
    response = client_a.post(f"/api/personal-channels/{personal.pk}/emergency-stop/")
    assert response.status_code == 200


def test_core_modules_do_not_import_the_personal_package():
    """The package must be removable: core code may only import it inside
    ``try: ... except ImportError`` (e.g. the Phase 3 pipeline's optional typing delay)."""
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2]
    allowed = {
        "providers/personal_unofficial",
        "channels/tests",
        "channels/providers/__init__.py",
        "groups/tests",
        "gifts/tests",
    }

    def guarded_imports(tree):
        ok = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Try) and any(
                isinstance(h.type, ast.Name) and h.type.id == "ImportError" for h in node.handlers
            ):
                for child in node.body:
                    for sub in ast.walk(child):
                        ok.add(id(sub))
        return ok

    for path in root.rglob("*.py"):
        rel = path.as_posix()
        if any(part in rel for part in allowed):
            continue
        tree = ast.parse(path.read_text())
        ok = guarded_imports(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom | ast.Import):
                names = (
                    [node.module or ""]
                    if isinstance(node, ast.ImportFrom)
                    else [a.name for a in node.names]
                )
                if any("personal_unofficial" in n for n in names):
                    assert id(node) in ok, f"{rel}:{node.lineno} imports it unguarded"


def test_personal_channels_are_tenant_scoped(enabled, personal, client_b, owner_b):
    assert client_b.get("/api/personal-channels/").json()["count"] == 0
    for url in ("", "login/start/", "emergency-stop/", "resume/", "limits/"):
        method = client_b.get if url in ("", "limits/") else client_b.post
        assert method(f"/api/personal-channels/{personal.pk}/{url}").status_code == 404


def test_oa_channels_are_not_listed(enabled, client_a, tenant_a, personal):
    ChannelFactory(tenant=tenant_a, channel_type="zalo_oa")
    body = client_a.get("/api/personal-channels/").json()
    assert [row["id"] for row in body["results"]] == [personal.pk]


# --- QR login ---------------------------------------------------------------------------


def test_login_needs_risk_acknowledgement_first(enabled, client_a, tenant_a):
    channel = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal")
    response = client_a.post(f"/api/personal-channels/{channel.pk}/login/start/")
    assert response.status_code == 400
    assert "xác nhận rủi ro" in response.json()["detail"]


def test_only_owner_can_login(enabled, personal, admin_a, viewer_a):
    for user in (admin_a, viewer_a):
        response = auth_client(user).post(f"/api/personal-channels/{personal.pk}/login/start/")
        assert response.status_code == 403


def test_qr_login_flow(enabled, client_a, personal):
    response = client_a.post(f"/api/personal-channels/{personal.pk}/login/start/")
    assert response.status_code == 201, response.json()
    login_id = response.json()["login_id"]
    assert response.json()["qr_image"].startswith("data:image/png;base64,")
    status_url = f"/api/personal-channels/{personal.pk}/login/status/"
    assert client_a.post(status_url, {"login_id": login_id}, "json").json()["state"] == "scanned"
    body = client_a.post(status_url, {"login_id": login_id}, "json").json()
    assert body["state"] == "confirmed" and body["account_id"] == "fake-zalo-account-1"
    assert "session" not in body
    personal.refresh_from_db()
    assert personal.status == Channel.Status.ACTIVE
    assert personal.session_data == f"fake-session-{login_id}"
    assert personal.mode == "assist"  # still the safe default; owner switches to auto
    with connection.cursor() as cursor:
        cursor.execute("SELECT session_data FROM zalo_channels_channel WHERE id=%s", [personal.pk])
        assert "fake-session" not in cursor.fetchone()[0]  # encrypted at rest
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert {"channel.personal_login_started", "channel.personal_logged_in"} <= actions
    for log in AuditLog.objects.all():
        assert "fake-session" not in json.dumps(log.changes)
    detail = client_a.get(f"/api/personal-channels/{personal.pk}/").json()
    assert detail["logged_in"] and detail["zalo_account_id"] == "fake-zalo-account-1"
    assert "session_data" not in detail


def test_login_rejects_unknown_or_expired_login_id(enabled, client_a, personal):
    status_url = f"/api/personal-channels/{personal.pk}/login/status/"
    assert client_a.post(status_url, {"login_id": "nope"}, "json").status_code == 400
    login_id = client_a.post(f"/api/personal-channels/{personal.pk}/login/start/").json()[
        "login_id"
    ]
    FakePersonalAdapter.expire(login_id)
    assert client_a.post(status_url, {"login_id": login_id}, "json").json()["state"] == "expired"
    assert AuditLog.objects.filter(action="channel.personal_login_failed").exists()
    personal.refresh_from_db()
    assert "pending_login" not in personal.config


def test_login_times_out_on_our_side(enabled, client_a, personal):
    login_id = client_a.post(f"/api/personal-channels/{personal.pk}/login/start/").json()[
        "login_id"
    ]
    personal.refresh_from_db()
    personal.config["pending_login"]["expires_at"] = (
        timezone.now() - timedelta(seconds=1)
    ).isoformat()
    personal.save()
    status_url = f"/api/personal-channels/{personal.pk}/login/status/"
    assert client_a.post(status_url, {"login_id": login_id}, "json").json()["state"] == "expired"


def test_same_zalo_account_cannot_be_connected_twice(enabled, client_a, personal, tenant_b):
    other = ChannelFactory(
        tenant=tenant_b,
        channel_type="zalo_personal",
        status=Channel.Status.ACTIVE,
        session_data="other-session",
        name="Kênh bí mật của tenant B",
        config={"zalo_account_id": "fake-zalo-account-1"},
    )
    assert other.pk
    login_id = client_a.post(f"/api/personal-channels/{personal.pk}/login/start/").json()[
        "login_id"
    ]
    status_url = f"/api/personal-channels/{personal.pk}/login/status/"
    client_a.post(status_url, {"login_id": login_id}, "json")
    response = client_a.post(status_url, {"login_id": login_id}, "json")
    assert response.status_code == 400
    assert "Kênh bí mật" not in response.json()["detail"]  # no cross-tenant leak
    personal.refresh_from_db()
    assert personal.session_data == "" and personal.status != Channel.Status.ACTIVE
    other.refresh_from_db()
    assert other.status == Channel.Status.ACTIVE and other.session_data == "other-session"


def _login(client, channel):
    login_id = client.post(f"/api/personal-channels/{channel.pk}/login/start/").json()["login_id"]
    status_url = f"/api/personal-channels/{channel.pk}/login/status/"
    client.post(status_url, {"login_id": login_id}, "json")
    return client.post(status_url, {"login_id": login_id}, "json")


def test_same_tenant_clash_names_the_channel(enabled, client_a, personal, tenant_a):
    ChannelFactory(
        tenant=tenant_a,
        channel_type="zalo_personal",
        status=Channel.Status.PAUSED,
        session_data="s",
        name="Kênh cũ",
        config={"zalo_account_id": "fake-zalo-account-1"},
    )
    response = _login(client_a, personal)
    assert response.status_code == 400 and "Kênh cũ" in response.json()["detail"]


@pytest.mark.parametrize(
    "status,session,stopped_kind",
    [
        (Channel.Status.RESTRICTED, "dead", "session_expired"),
        (Channel.Status.RESTRICTED, "dead", "kicked"),
        (Channel.Status.DISCONNECTED, "", None),
    ],
)
def test_dead_channel_does_not_hold_the_account(
    enabled, client_a, personal, tenant_b, status, session, stopped_kind
):
    """2026-11-30: a kicked channel kept blocking its own account from logging in again."""
    config = {"zalo_account_id": "fake-zalo-account-1"}
    if stopped_kind:
        config["auto_stopped"] = {"kind": stopped_kind, "detail": "", "at": "x"}
    old = ChannelFactory(
        tenant=tenant_b,
        channel_type="zalo_personal",
        status=status,
        session_data=session,
        config=config,
    )
    response = _login(client_a, personal)
    assert response.status_code == 200, response.json()
    personal.refresh_from_db()
    assert personal.status == Channel.Status.ACTIVE
    old.refresh_from_db()
    assert old.status == Channel.Status.DISCONNECTED and old.session_data == ""
    assert "zalo_account_id" not in old.config
    assert AuditLog.objects.filter(
        action="channel.personal_account_released", object_id=str(old.pk)
    ).exists()


def test_released_channel_says_which_channel_runs_the_nick(
    enabled, client_a, personal, tenant_a, tenant_b
):
    """30/12/2026: one nick on three channels of a tenant; each QR scan kicked the others."""
    old = ChannelFactory(
        tenant=tenant_a,
        channel_type="zalo_personal",
        name="Kênh thừa",
        status=Channel.Status.RESTRICTED,
        session_data="dead",
        config={
            "zalo_account_id": "fake-zalo-account-1",
            "auto_stopped": {"kind": "kicked", "detail": "", "at": "x"},
        },
    )
    assert _login(client_a, personal).status_code == 200
    old.refresh_from_db()
    assert old.config["released_account_id"] == "fake-zalo-account-1"
    listed = {c["id"]: c for c in client_a.get("/api/channels/").json()["results"]}
    assert listed[old.pk]["same_nick_channel"] == personal.name
    assert listed[personal.pk]["same_nick_channel"] == ""
    row = next(r for r in health.channel_rows(tenant_a, probe_sidecar=False) if r["id"] == old.pk)
    assert personal.name in row["problem"] and "quét lại mã QR" in row["problem"]
    # Another tenant's channel with the same account is never named.
    theirs = ChannelFactory(
        tenant=tenant_b,
        channel_type="zalo_personal",
        status=Channel.Status.DISCONNECTED,
        config={"released_account_id": "fake-zalo-account-1"},
    )
    assert running_elsewhere(theirs, Channel.objects.for_tenant(tenant_b).alive()) is None


def test_old_released_channel_is_matched_by_nick_name(enabled, live, tenant_a):
    """Channels released before the account id was remembered only kept the nick name."""
    live.connected_at = timezone.now()
    live.config = {**live.config, "zalo_display_name": "Phan Quỳnh"}
    live.save()
    old = ChannelFactory(
        tenant=tenant_a,
        channel_type="zalo_personal",
        status=Channel.Status.DISCONNECTED,
        config={"zalo_display_name": "Phan Quỳnh"},
    )
    assert running_elsewhere(old, [live, old]) == live
    old.config = {"zalo_display_name": "Người khác"}
    assert running_elsewhere(old, [live, old]) is None


def test_restricted_for_a_real_restriction_still_holds_the_account(
    enabled, client_a, personal, tenant_b
):
    ChannelFactory(
        tenant=tenant_b,
        channel_type="zalo_personal",
        status=Channel.Status.RESTRICTED,
        session_data="s",
        config={
            "zalo_account_id": "fake-zalo-account-1",
            "auto_stopped": {"kind": "blocked", "detail": "", "at": "x"},
        },
    )
    assert _login(client_a, personal).status_code == 400


def test_qr_login_after_expired_session_brings_back_auto(enabled, client_a, live):
    """Expired session: "resume" is refused, a new QR login restores the channel and mode."""
    FakePersonalAdapter.fail_next_restore("session_expired")
    assert control.keep_session(live) == "stopped"
    live.refresh_from_db()
    assert live.mode == "assist"
    response = client_a.post(
        f"/api/personal-channels/{live.pk}/resume/", {"restriction_reviewed": True}, "json"
    )
    assert response.status_code == 400 and "Quét lại mã QR" in response.json()["detail"]
    assert _login(client_a, live).status_code == 200
    live.refresh_from_db()
    assert live.status == Channel.Status.ACTIVE and live.mode == "auto"
    assert "auto_stopped" not in live.config and "mode_before_stop" not in live.config


def test_qr_login_after_real_restriction_stays_in_assist(enabled, client_a, live):
    control.auto_stop(live, "blocked", "x")
    assert _login(client_a, live).status_code == 200
    live.refresh_from_db()
    assert live.status == Channel.Status.ACTIVE and live.mode == "assist"


def test_logout_wipes_session(enabled, client_a, live):
    response = client_a.post(f"/api/personal-channels/{live.pk}/logout/")
    assert response.status_code == 200
    live.refresh_from_db()
    assert live.session_data == "" and live.status == Channel.Status.DISCONNECTED


# --- Send guard -------------------------------------------------------------------------


def test_reply_to_someone_who_wrote_first_is_sent(enabled, conversation):
    result = dispatch_reply(conversation, "Dạ em chào anh")
    assert result.sent
    assert FakePersonalAdapter.sent == [(conversation.channel_id, "zuid-khach-1", "Dạ em chào anh")]
    conversation.channel.refresh_from_db()
    assert "last_sent_at" in conversation.channel.config


def test_never_starts_a_conversation(enabled, live):
    contact = ContactFactory(channel=live, has_messaged_first=False)
    with pytest.raises(ReplyNotAllowed):
        dispatch_reply(ConversationFactory(contact=contact), "Chào bạn")
    # Flag set but no inbound message stored: still refused by the guard.
    contact2 = ContactFactory(channel=live, has_messaged_first=True)
    with pytest.raises(SendFailed, match="no_inbound"):
        dispatch_reply(ConversationFactory(contact=contact2), "Chào bạn")
    assert FakePersonalAdapter.sent == []


def test_reply_window(enabled, live):
    contact = ContactFactory(channel=live)
    conv = ConversationFactory(contact=contact)
    inbound(conv, minutes_ago=25 * 60)
    with pytest.raises(SendFailed, match="reply_window_passed"):
        dispatch_reply(conv, "Dạ")


def test_not_faster_than_a_person(enabled, live):
    conv = ConversationFactory(contact=ContactFactory(channel=live))
    inbound(conv, minutes_ago=0)
    with pytest.raises(SendFailed) as exc:
        dispatch_reply(conv, "Dạ")
    assert "too_fast" in str(exc.value) and exc.value.retry_after >= 1


@pytest.mark.parametrize(
    ("setting", "reason"),
    [
        ({"ZALO_PERSONAL_MAX_PER_MINUTE": 1}, "rate_minute"),
        ({"ZALO_PERSONAL_MAX_PER_HOUR": 1}, "rate_hour"),
        ({"ZALO_PERSONAL_MAX_PER_DAY": 1}, "rate_day"),
        ({"ZALO_PERSONAL_MAX_PER_CONTACT_PER_HOUR": 1}, "rate_contact"),
    ],
)
def test_caps(enabled, conversation, setting, reason):
    app_sent(conversation, minutes_ago=0.5 if reason == "rate_minute" else 5)
    with override_settings(ZALO_PERSONAL_MIN_GAP_SECONDS=0, **setting):
        decision = check_send(conversation.channel, conversation.contact)
    assert not decision.allowed and decision.reason == reason
    assert decision.retry_after_seconds


def test_min_gap_uses_lock_marker(enabled, conversation):
    channel = conversation.channel
    channel.config = {**channel.config, "last_sent_at": timezone.now().isoformat()}
    channel.save()
    decision = check_send(channel, conversation.contact)
    assert decision.reason == "min_gap"


def test_owner_typed_messages_do_not_use_the_ai_quota(enabled, conversation):
    MessageFactory(conversation=conversation, direction="outbound")  # echo, not "out-"
    with override_settings(ZALO_PERSONAL_MAX_PER_DAY=1, ZALO_PERSONAL_MIN_GAP_SECONDS=0):
        assert check_send(conversation.channel, conversation.contact).allowed


def test_channel_config_can_only_tighten_limits(enabled, conversation):
    channel = conversation.channel
    app_sent(conversation, minutes_ago=5)
    channel.config = {**channel.config, "limits": {"per_day": 1000}}
    with override_settings(ZALO_PERSONAL_MAX_PER_DAY=1, ZALO_PERSONAL_MIN_GAP_SECONDS=0):
        assert check_send(channel, conversation.contact).reason == "rate_day"
    channel.config["limits"] = {"per_day": 1, "min_gap_seconds": 0}
    with override_settings(ZALO_PERSONAL_MIN_GAP_SECONDS=0):
        assert check_send(channel, conversation.contact).reason == "rate_day"


def test_consultant_channel_sends_at_night(enabled, conversation):
    """07/12/2026: "AI - Trợ lý Thầy Sơn" answers 24/7 (nights, weekends, holidays)."""
    channel = conversation.channel
    channel.config = {**channel.config, "speak_as": "consultant"}
    channel.save()
    with override_settings(ZALO_PERSONAL_SEND_WINDOW="07:30-21:30"):
        now = timezone.localtime()
        night = now.replace(hour=23, minute=0, second=0, microsecond=0)
        if night < now + timedelta(minutes=5):
            night = (now + timedelta(days=1)).replace(hour=1, minute=0, second=0, microsecond=0)
        decision = check_send(channel, conversation.contact, now=night)
        limits = Limits.for_channel(channel)
    assert decision.reason != "outside_hours"
    assert limits.window_start == limits.window_end
    # Caps still apply to the consultant channel.
    assert limits.per_day == settings.ZALO_PERSONAL_MAX_PER_DAY


def test_time_window(enabled, conversation):
    with override_settings(ZALO_PERSONAL_SEND_WINDOW="07:30-21:30"):
        # A night time a few minutes to a few hours ahead: always after the fixture's last
        # message and always inside the 24 h reply window, whatever time the suite runs.
        # Today's 23:00, or 01:00 tomorrow when 23:00 is too close or past (the next day's
        # 23:00 would be more than 24 h away when the suite runs between 22:55 and 23:00).
        now = timezone.localtime()
        night = now.replace(hour=23, minute=0, second=0, microsecond=0)
        if night < now + timedelta(minutes=5):
            night = (now + timedelta(days=1)).replace(hour=1, minute=0, second=0, microsecond=0)
        decision = check_send(conversation.channel, conversation.contact, now=night)
    assert decision.reason == "outside_hours" and decision.retry_after_seconds > 0
    start, end = parse_window("20:00-02:00")
    assert in_window(night, start, end)
    assert not in_window(night.replace(hour=12), start, end)
    with pytest.raises(Exception, match="SEND_WINDOW"):
        parse_window("bad")


def test_global_kill_switch(enabled, conversation):
    with override_settings(ZALO_PERSONAL_EMERGENCY_STOP=True):
        with pytest.raises(SendFailed, match="global_stop"):
            dispatch_reply(conversation, "Dạ")


def test_guard_needs_current_risk_acknowledgement(enabled, conversation):
    ChannelRiskAcknowledgement.objects.update(revoked_at=timezone.now())
    assert check_send(conversation.channel, conversation.contact).reason in {
        "risk_not_acknowledged"
    }


def test_contact_of_another_channel_is_refused(enabled, conversation, tenant_b):
    other = ContactFactory(channel=ChannelFactory(tenant=tenant_b, channel_type="zalo_personal"))
    assert check_send(conversation.channel, other).reason == "unknown_contact"


def test_human_delay_is_bounded():
    import random

    rng = random.Random(1)
    short = human_delay_seconds("Dạ", rng)
    long = human_delay_seconds("x" * 5000, rng)
    assert 1 <= short <= 10 and long == 45


# --- Emergency stop / resume / auto-stop -------------------------------------------------


def test_emergency_stop_and_resume(enabled, conversation, admin_a, client_a):
    channel = conversation.channel
    response = auth_client(admin_a).post(
        f"/api/personal-channels/{channel.pk}/emergency-stop/", {"reason": "kiểm tra"}, "json"
    )
    assert response.status_code == 200
    channel.refresh_from_db()
    assert channel.status == Channel.Status.PAUSED and channel.mode == "assist"
    assert AuditLog.objects.filter(action="channel.personal_emergency_stop").exists()
    # assist mode: the draft goes to the owner's inbox, nothing is sent
    assert dispatch_reply(conversation, "Dạ").pending is not None
    assert FakePersonalAdapter.sent == []
    assert (
        auth_client(admin_a).post(f"/api/personal-channels/{channel.pk}/resume/").status_code == 403
    )
    response = client_a.post(f"/api/personal-channels/{channel.pk}/resume/")
    assert response.status_code == 200, response.json()
    channel.refresh_from_db()
    assert channel.status == Channel.Status.ACTIVE and channel.mode == "auto"
    assert "emergency_stop" not in channel.config


def test_restriction_sign_stops_channel_and_tells_owner(enabled, conversation, owner_a, client_a):
    owner_a.email = "chu@example.com"
    owner_a.save()
    received = []
    control.personal_channel_auto_stopped.connect(
        lambda **kw: received.append(kw["kind"]), weak=False, dispatch_uid="t"
    )
    FakePersonalAdapter.fail_next("blocked")
    with pytest.raises(SendFailed, match="restricted:blocked"):
        dispatch_reply(conversation, "Dạ")
    control.personal_channel_auto_stopped.disconnect(dispatch_uid="t")
    channel = Channel.objects.get(pk=conversation.channel_id)  # persisted despite the failure
    assert channel.status == Channel.Status.RESTRICTED and channel.mode == "assist"
    assert channel.config["auto_stopped"]["kind"] == "blocked"
    assert received == ["blocked"]
    assert mail.outbox and mail.outbox[0].to == ["chu@example.com"]
    assert AuditLog.objects.filter(action="channel.personal_auto_stopped").exists()
    resume_url = f"/api/personal-channels/{channel.pk}/resume/"
    assert client_a.post(resume_url).status_code == 400
    response = client_a.post(resume_url, {"restriction_reviewed": True}, "json")
    assert response.status_code == 200
    channel.refresh_from_db()
    assert channel.status == Channel.Status.ACTIVE and channel.mode == "auto"


def test_consecutive_failures_auto_stop(enabled, conversation):
    FakePersonalAdapter.fail_next("error", "error", "error")
    for _ in range(2):
        with pytest.raises(SendFailed):
            dispatch_reply(conversation, "Dạ")
    assert Channel.objects.get(pk=conversation.channel_id).status == Channel.Status.ACTIVE
    with pytest.raises(SendFailed):
        dispatch_reply(conversation, "Dạ")
    channel = Channel.objects.get(pk=conversation.channel_id)
    assert channel.config["auto_stopped"]["kind"] == "too_many_failures"


def test_success_resets_failure_counter(enabled, conversation):
    FakePersonalAdapter.fail_next("error")
    with pytest.raises(SendFailed):
        dispatch_reply(conversation, "Dạ")
    assert dispatch_reply(conversation, "Dạ").sent
    assert Channel.objects.get(pk=conversation.channel_id).config["consecutive_failures"] == 0


def test_resume_requirements(enabled, client_a, personal):
    url = f"/api/personal-channels/{personal.pk}/resume/"
    assert "đăng nhập" in client_a.post(url).json()["detail"].lower()
    personal.session_data = "s"
    personal.save()
    ChannelRiskAcknowledgement.objects.update(revoked_at=timezone.now())
    assert "xác nhận rủi ro" in client_a.post(url).json()["detail"]


def test_limits_endpoint(enabled, client_a, conversation, viewer_a):
    app_sent(conversation, minutes_ago=5)
    body = (
        auth_client(viewer_a)
        .get(f"/api/personal-channels/{conversation.channel_id}/limits/")
        .json()
    )
    assert body["can_send"] and body["usage"]["day"] == 1
    assert body["limits"]["send_window"] == "00:00-00:00"


# --- Sidecar events (webhook) ------------------------------------------------------------


def post_event(client, channel, payload, secret=SECRET):
    body = json.dumps(payload).encode()
    ts = str(int(time.time()))
    return client.generic(
        "POST",
        f"/webhooks/zalo-personal/{channel.webhook_key}/",
        body,
        content_type="application/json",
        HTTP_X_ZP_TIMESTAMP=ts,
        HTTP_X_ZP_SIGNATURE=sign(secret, ts, body),
    )


def message_event(msg_id="m1", thread_id="zuid-new", text="Chào shop", **extra):
    return {
        "type": "message",
        "event_id": f"k:{msg_id}",
        "account_id": "fake-zalo-account-1",
        "message": {
            "thread_id": thread_id,
            "thread_type": "user",
            "from_id": thread_id,
            "from_name": "Khách Mới",
            "msg_id": msg_id,
            "text": text,
            "ts": int(time.time() * 1000),
            "is_self": False,
            **extra,
        },
    }


def test_inbound_message_from_sidecar(enabled, client, live, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        assert post_event(client, live, message_event()).json()["status"] == "ok"
    message = Message.objects.get(zalo_message_id="m1")
    assert message.direction == "inbound" and message.content == "Chào shop"
    contact = message.conversation.contact
    assert contact.has_messaged_first and contact.display_name == "Khách Mới"
    assert contact.tenant_id == live.tenant_id and not contact.has_consent
    # duplicate delivery is ignored
    assert post_event(client, live, message_event()).json()["status"] == "duplicate"


def test_owner_own_message_is_stored_outbound(
    enabled, client, live, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        post_event(client, live, message_event("m2", is_self=True))
    message = Message.objects.get(zalo_message_id="m2")
    assert message.direction == "outbound"
    assert not message.conversation.contact.has_messaged_first


def test_group_messages_are_ignored(enabled, client, live, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        post_event(client, live, message_event("g1", thread_type="group"))
    assert not Message.objects.filter(zalo_message_id="g1").exists()


def group_event(msg_id="g1", thread_id="group-1", mentions_me=False, quote=None, **extra):
    return {
        "type": "message",
        "event_id": f"k:{msg_id}",
        "account_id": "fake-zalo-account-1",
        "message": {
            "thread_id": thread_id,
            "thread_type": "group",
            "from_id": "member-1",
            "from_name": "Lan Phạm",
            "msg_id": msg_id,
            "text": "Chào cả nhóm",
            "ts": int(time.time() * 1000),
            "is_self": False,
            "mentions_me": mentions_me,
            "quote": quote,
            "replies_to_me": bool(quote and quote.get("from_id") == "fake-zalo-account-1"),
            **extra,
        },
    }


def test_group_message_never_stored_until_the_group_is_enabled(
    enabled, client, live, django_capture_on_commit_callbacks
):
    from apps.groups.models import GroupMessage, GroupStatus, ZaloGroup

    with django_capture_on_commit_callbacks(execute=True):
        response = post_event(client, live, group_event())
    assert response.json()["status"] == "ok"
    group = ZaloGroup.objects.get(channel=live, zalo_group_id="group-1")
    assert group.status == GroupStatus.OFF  # off by default (decision 02/12/2026)
    assert not GroupMessage.objects.filter(group=group).exists()


def test_group_message_is_stored_once_an_admin_turns_the_group_on(
    enabled, client, live, django_capture_on_commit_callbacks
):
    from apps.groups.models import GroupMessage, GroupReplyDraft, GroupStatus, ZaloGroup

    ZaloGroup.objects.create(
        tenant=live.tenant,
        channel=live,
        zalo_group_id="group-1",
        name="Lớp K12",
        status=GroupStatus.ACTIVE,
    )
    with django_capture_on_commit_callbacks(execute=True):
        post_event(client, live, group_event(mentions_me=True))
    message = GroupMessage.objects.get(group__zalo_group_id="group-1")
    assert message.from_name == "Lan Phạm"
    assert message.mentions_me is True
    # A direct mention queues a draft for the owner to approve, never an auto-send.
    assert GroupReplyDraft.objects.filter(trigger_message=message, status="pending").exists()
    # Tin của khách khác nói chuyện với nhau (không @ ai) thì trợ lý im lặng.
    with django_capture_on_commit_callbacks(execute=True):
        post_event(client, live, group_event("g2", mentions_me=False))
    quiet = GroupMessage.objects.get(zalo_msg_id="g2")
    assert not GroupReplyDraft.objects.filter(trigger_message=quiet).exists()


def test_being_removed_from_a_group_stops_only_that_group(
    enabled, client, live, django_capture_on_commit_callbacks
):
    from apps.groups.models import GroupStatus, ZaloGroup

    group = ZaloGroup.objects.create(
        tenant=live.tenant, channel=live, zalo_group_id="group-1", status=GroupStatus.ACTIVE
    )
    removal = {
        "type": "group_event",
        "account_id": "fake-zalo-account-1",
        "thread_id": "group-1",
        "event": "removed_from_group",
    }
    with django_capture_on_commit_callbacks(execute=True):
        post_event(client, live, removal)
    group.refresh_from_db()
    assert group.status == GroupStatus.REMOVED
    live.refresh_from_db()
    assert live.status == Channel.Status.ACTIVE  # the 1-1 channel itself is unaffected


def test_webhook_rejects_bad_signature_and_unknown_channel(enabled, client, live):
    assert post_event(client, live, message_event(), secret="wrong").status_code == 401
    other = ChannelFactory(channel_type="zalo_oa")
    body = json.dumps(message_event()).encode()
    ts = str(int(time.time()))
    response = client.generic(
        "POST",
        f"/webhooks/zalo-personal/{other.webhook_key}/",
        body,
        content_type="application/json",
        HTTP_X_ZP_TIMESTAMP=ts,
        HTTP_X_ZP_SIGNATURE=sign(SECRET, ts, body),
    )
    assert response.status_code == 404
    old = str(int(time.time()) - 3600)
    response = client.generic(
        "POST",
        f"/webhooks/zalo-personal/{live.webhook_key}/",
        body,
        content_type="application/json",
        HTTP_X_ZP_TIMESTAMP=old,
        HTTP_X_ZP_SIGNATURE=sign(SECRET, old, body),
    )
    assert response.status_code == 401


def test_restriction_event_stops_channel(enabled, client, live):
    payload = {
        "type": "restriction",
        "account_id": "fake-zalo-account-1",
        "restriction": {"kind": "kicked", "detail": "listener closed (3003)"},
    }
    assert post_event(client, live, payload).json()["status"] == "stopped"
    live.refresh_from_db()
    assert live.status == Channel.Status.RESTRICTED and live.config["auto_stopped"]["kind"] == (
        "kicked"
    )


def test_event_from_another_account_stops_channel(enabled, client, live):
    payload = message_event()
    payload["account_id"] = "someone-else"
    assert post_event(client, live, payload).json()["status"] == "stopped"
    live.refresh_from_db()
    assert live.config["auto_stopped"]["kind"] == "account_changed"


def test_session_update_event(enabled, client, live):
    payload = {"type": "session_updated", "account_id": "fake-zalo-account-1", "session": "new"}
    assert post_event(client, live, payload).status_code == 200
    live.refresh_from_db()
    assert live.session_data == "new"
    assert post_event(client, live, {"type": "other"}).json()["status"] == "ignored"


# --- Sidecar adapter (HTTP contract) -----------------------------------------------------


class FakeSidecar:
    def __init__(self):
        self.calls = []
        self.sessions = set()
        self.send_response = {"ok": True, "message_id": "77"}
        self.has_state = True  # False = sidecar built before the keep-alive route
        self.live_account = "a1"

    def handler(self, request: httpx.Request):
        body = request.content
        ts = request.headers["x-zp-timestamp"]
        assert request.headers["x-zp-signature"] == sign(SECRET, ts, body)
        path = request.url.path
        payload = json.loads(body or b"{}")
        self.calls.append((request.method, path))
        key = path.split("/")[3] if path.startswith("/v1/sessions/") else ""
        if path.endswith("/login"):
            return httpx.Response(
                200,
                json={
                    "login_id": "11111111-1111-1111-1111-111111111111",
                    "qr_image": "data:image/png;base64,AAA",
                    "expires_at": "2030-01-01T00:00:00.000Z",
                },
            )
        if path.endswith("/status"):
            return httpx.Response(
                200,
                json={
                    "state": "confirmed",
                    "account_id": "a1",
                    "display_name": "C",
                    "session": "s",
                },
            )
        if path.endswith("/state") and self.has_state:
            if key in self.sessions:
                return httpx.Response(200, json={"live": True, "account_id": self.live_account})
            return httpx.Response(200, json={"live": False})
        if path.endswith("/restore"):
            if payload.get("session") != "good":
                return httpx.Response(200, json={"ok": False, "restriction": "session_expired"})
            self.sessions.add(key)
            return httpx.Response(200, json={"ok": True, "account_id": "a1"})
        if path.endswith("/send"):
            if key not in self.sessions:
                return httpx.Response(409, json={"ok": False, "error": "no_session"})
            return httpx.Response(200, json=self.send_response)
        if path.endswith("/react"):
            return httpx.Response(200, json={"ok": payload.get("icon") == "/-heart"})
        if path.endswith("/sticker"):
            if payload.get("keyword") == "none":
                return httpx.Response(200, json={"ok": False, "error": "no_sticker"})
            return httpx.Response(200, json={"ok": True, "message_id": "s1"})
        if request.method == "DELETE":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"error": "not_found"})


@pytest.fixture
def sidecar():
    fake = FakeSidecar()
    with use_transport(httpx.MockTransport(fake.handler)):
        yield fake


def test_sidecar_adapter_login(sidecar, live):
    adapter = SidecarAdapter()
    challenge = adapter.start_login(live)
    assert challenge.login_id and challenge.expires_at.year == 2030
    status = adapter.login_status(live, challenge.login_id)
    assert status.state == LoginState.CONFIRMED and status.session == "s"
    adapter.logout(live)
    assert sidecar.calls[0] == ("POST", f"/v1/sessions/{live.webhook_key}/login")


def test_sidecar_adapter_restores_session_then_sends(sidecar, live):
    live.session_data = "good"
    live.config = {"zalo_account_id": "a1"}
    result = SidecarAdapter().send_text(live, "u1", "Dạ")
    assert result.ok and result.message_id == "77"
    assert [c[1].rsplit("/", 1)[1] for c in sidecar.calls] == ["send", "restore", "send"]


def test_sidecar_adapter_restriction_signals(sidecar, live):
    live.session_data = "bad"
    with pytest.raises(RestrictionDetected, match="session_expired"):
        SidecarAdapter().send_text(live, "u1", "Dạ")
    live.session_data = "good"
    live.config = {"zalo_account_id": "other-account"}
    with pytest.raises(RestrictionDetected, match="account_changed"):
        SidecarAdapter().send_text(live, "u1", "Dạ")
    live.config = {"zalo_account_id": "a1"}
    sidecar.send_response = {"ok": False, "error": "bị chặn", "restriction": "blocked"}
    with pytest.raises(RestrictionDetected, match="blocked"):
        SidecarAdapter().send_text(live, "u1", "Dạ")
    sidecar.send_response = {"ok": False, "error": "timeout"}
    assert SidecarAdapter().send_text(live, "u1", "Dạ").error == "timeout"


def test_sidecar_adapter_needs_configuration(live):
    with override_settings(ZALO_PERSONAL_SIDECAR_URL=""), pytest.raises(SidecarError):
        SidecarAdapter().start_login(live)


def test_sidecar_unreachable_counts_as_failure(enabled, conversation):
    def down(request):
        raise httpx.ConnectError("down")

    with (
        override_settings(ZALO_CHANNEL_BACKEND="real"),
        use_transport(httpx.MockTransport(down)),
    ):
        with pytest.raises(SendFailed, match="sidecar unreachable"):
            dispatch_reply(conversation, "Dạ")
    assert Channel.objects.get(pk=conversation.channel_id).config["consecutive_failures"] == 1


def test_sidecar_error_is_shown_nicely(enabled, client_a, personal):
    with (
        override_settings(ZALO_CHANNEL_BACKEND="real", ZALO_PERSONAL_SIDECAR_SECRET=""),
    ):
        response = client_a.post(f"/api/personal-channels/{personal.pk}/login/start/")
    assert response.status_code == 503 and "tạm ngừng" in response.json()["detail"]


def test_sidecar_down_on_new_tenant_login_is_logged_and_friendly(
    enabled, client_a, personal, caplog
):
    # Field report 2026-12-02: a new tenant's first QR login hit a stopped sidecar container;
    # the user saw a technical message and the web log said nothing about why.
    import logging

    import httpx

    from apps.channels.providers.http import use_transport

    def down(request):
        raise httpx.ConnectError("Name or service not known")

    with (
        override_settings(ZALO_CHANNEL_BACKEND="real"),
        use_transport(httpx.MockTransport(down)),
        caplog.at_level(logging.ERROR),
    ):
        response = client_a.post(f"/api/personal-channels/{personal.pk}/login/start/")
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert "quản trị viên" in detail and "sidecar" not in detail
    assert any("sidecar call failed" in r.getMessage() for r in caplog.records)


# --- Regression: auto-reply silently stopped after the sidecar / Docker restarted -----------
#
# Field report (2026-11-29): the sidecar held 0 sessions after five restarts while the channel
# still said "active" + "auto"; no inbound message arrived for 36 hours, so the AI never
# answered. Also a dropped connection (close 1006) stopped the channel until the owner
# resumed it by hand.


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


# --- Keep-alive beat job -------------------------------------------------------------------


def test_lost_session_is_reattached_by_the_beat_job(enabled, live):
    # Sidecar restarted: it holds no session, the DB still says active.
    assert ensure_personal_sessions() == {"restored": 1}
    assert FakePersonalAdapter.live == {live.pk}
    assert AuditLog.objects.filter(
        action="channel.personal_session_restored", object_id=str(live.pk)
    ).exists()
    # Next tick: nothing to do, no second login.
    assert ensure_personal_sessions() == {"live": 1}
    assert FakePersonalAdapter.restores == 1


def test_keep_alive_repushes_the_group_allowlist_every_tick(enabled, live):
    # Field report (2026-12-03): a deploy restarted the sidecar, the session came back by
    # itself, but the group allowlist (kept only in the sidecar's memory) stayed empty —
    # a group the owner had already bật looked "active" in Django yet never forwarded a
    # single message, because nothing re-pushed the allowlist except clicking bật/tắt again.
    from apps.groups.models import GroupStatus, ZaloGroup

    group = ZaloGroup.objects.create(
        tenant=live.tenant, channel=live, zalo_group_id="g1", status=GroupStatus.ACTIVE
    )
    assert ensure_personal_sessions() == {"restored": 1}
    assert FakePersonalAdapter.group_allowlists.get(live.pk) == [group.zalo_group_id]

    # The sidecar "forgets" again (simulated restart) without anyone touching bật/tắt.
    FakePersonalAdapter.group_allowlists[live.pk] = []
    assert ensure_personal_sessions() == {"live": 1}
    assert FakePersonalAdapter.group_allowlists.get(live.pk) == [group.zalo_group_id]


def test_keep_alive_never_touches_stopped_or_unready_channels(enabled, live, owner_a):
    live.config = {**live.config, "emergency_stop": {"by": owner_a.pk}}
    live.save()
    assert control.keep_session(live) == "skipped"
    live.config = {"auto_stopped": {"kind": "kicked"}}
    live.save()
    assert control.keep_session(live) == "skipped"
    for status in (Channel.Status.PAUSED, Channel.Status.RESTRICTED, Channel.Status.DISCONNECTED):
        live.config, live.status = {}, status
        live.save()
        assert control.keep_session(live) == "skipped"
    assert ensure_personal_sessions() == {}
    assert FakePersonalAdapter.restores == 0


def test_keep_alive_needs_session_and_risk_acknowledgement(enabled, tenant_a):
    channel = ChannelFactory(
        tenant=tenant_a, channel_type="zalo_personal", status=Channel.Status.ACTIVE
    )
    channel.session_data = "s"
    channel.save()
    assert control.keep_session(channel) == "skipped"  # no risk acknowledgement
    other = ChannelFactory(tenant=tenant_a, channel_type="zalo_oa", status="active")
    assert control.keep_session(other) == "skipped"


def test_keep_alive_off_with_flag_or_global_stop(live):
    assert ensure_personal_sessions() == {}  # flag off (test settings)
    with ENABLED, override_settings(ZALO_PERSONAL_EMERGENCY_STOP=True):
        assert control.keep_session(live) == "skipped"
    assert FakePersonalAdapter.restores == 0


def test_expired_session_stops_channel_instead_of_looping(enabled, live):
    FakePersonalAdapter.fail_next_restore("session_expired")
    assert control.keep_session(live) == "stopped"
    live.refresh_from_db()
    assert live.status == Channel.Status.RESTRICTED
    assert live.config["auto_stopped"]["kind"] == "session_expired"
    assert ensure_personal_sessions() == {}  # stopped channels are left to the owner


def test_keep_alive_covers_every_tenant(enabled, live, owner_a):
    from tests.factories import TenantFactory, UserFactory

    tenant_b = TenantFactory()
    owner_b = UserFactory(tenant=tenant_b, role="owner")
    other = ChannelFactory(tenant=tenant_b, channel_type="zalo_personal", status="active")
    acknowledge(other, owner_b)
    other.session_data = "s-b"
    other.save()
    assert ensure_personal_sessions() == {"restored": 2}
    assert FakePersonalAdapter.live == {live.pk, other.pk}


def test_single_channel_task_and_lock(enabled, live):
    assert ensure_personal_session(live.pk) == "restored"
    assert ensure_personal_session(999999) is None
    cache.add(f"zalo-personal-keep-{live.pk}", 1)
    assert ensure_personal_session(live.pk) == "busy"


def test_beat_schedule_has_keep_alive():
    from django.conf import settings

    entry = settings.CELERY_BEAT_SCHEDULE["zalo-personal-keep-sessions"]
    assert entry["task"] == (
        "apps.channels.providers.personal_unofficial.tasks.ensure_personal_sessions"
    )
    from config.celery import app

    app.loader.import_default_modules()
    assert entry["task"] in app.tasks


# --- Dropped connection: reconnect, do not stop ---------------------------------------------


def _disconnect(client, channel, code=1006):
    return post_event(
        client,
        channel,
        {
            "type": "restriction",
            "account_id": "fake-zalo-account-1",
            "restriction": {"kind": "disconnected", "detail": f"listener closed ({code})"},
        },
    )


def test_dropped_connection_reconnects(enabled, client, live, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        assert _disconnect(client, live).json()["status"] == "reconnecting"
    live.refresh_from_db()
    assert live.status == Channel.Status.ACTIVE and live.mode == "auto"
    assert "auto_stopped" not in live.config and len(live.config["reconnects"]) == 1
    assert FakePersonalAdapter.live == {live.pk}  # re-attached right away
    assert AuditLog.objects.filter(action="channel.personal_disconnected").exists()


def test_flapping_connection_still_stops(enabled, client, live):
    with override_settings(ZALO_PERSONAL_MAX_RECONNECTS_PER_HOUR=2):
        assert _disconnect(client, live).json()["status"] == "reconnecting"
        assert _disconnect(client, live).json()["status"] == "reconnecting"
        assert _disconnect(client, live).json()["status"] == "stopped"
    live.refresh_from_db()
    assert live.status == Channel.Status.RESTRICTED
    assert live.config["auto_stopped"]["kind"] == "disconnected"


def test_old_reconnects_expire(enabled, client, live):
    live.config = {**live.config, "reconnects": ["2000-01-01T00:00:00+00:00", "bad"]}
    live.save()
    with override_settings(ZALO_PERSONAL_MAX_RECONNECTS_PER_HOUR=1):
        assert _disconnect(client, live).json()["status"] == "reconnecting"
    live.refresh_from_db()
    assert len(live.config["reconnects"]) == 1


def test_auto_reconnect_off_keeps_old_behaviour(enabled, client, live):
    with override_settings(ZALO_PERSONAL_AUTO_RECONNECT=False):
        assert _disconnect(client, live).json()["status"] == "stopped"
    live.refresh_from_db()
    assert live.status == Channel.Status.RESTRICTED


@pytest.mark.parametrize("kind", ["kicked", "session_conflict", "blocked"])
def test_kick_and_restrictions_still_stop_at_once(enabled, client, live, kind):
    payload = {
        "type": "restriction",
        "account_id": "fake-zalo-account-1",
        "restriction": {"kind": kind, "detail": "x"},
    }
    assert post_event(client, live, payload).json()["status"] == "stopped"
    live.refresh_from_db()
    assert live.status == Channel.Status.RESTRICTED


# --- Sidecar adapter contract ----------------------------------------------------------------


def test_sidecar_ensure_session_restores_once(sidecar, live):
    live.session_data = "good"
    live.config = {"zalo_account_id": "a1"}
    adapter = SidecarAdapter()
    assert adapter.ensure_session(live) == "restored"
    assert adapter.ensure_session(live) == "live"
    assert [c[1].rsplit("/", 1)[1] for c in sidecar.calls] == ["state", "restore", "state"]


def test_sidecar_ensure_session_detects_other_account(sidecar, live):
    live.session_data = "good"
    live.config = {"zalo_account_id": "a1"}
    sidecar.sessions.add(str(live.webhook_key))
    sidecar.live_account = "someone-else"
    with pytest.raises(RestrictionDetected, match="account_changed"):
        SidecarAdapter().ensure_session(live)


def test_sidecar_ensure_session_bad_session(sidecar, live):
    live.session_data = "bad"
    with pytest.raises(RestrictionDetected, match="session_expired"):
        SidecarAdapter().ensure_session(live)


def test_older_sidecar_without_state_route_is_left_alone(sidecar, live):
    sidecar.has_state = False
    live.session_data = "good"
    assert SidecarAdapter().ensure_session(live) == "unsupported"
    assert [c[1].rsplit("/", 1)[1] for c in sidecar.calls] == ["state"]  # no blind re-login


def test_sidecar_unreachable_is_not_a_restriction(enabled, live):
    import httpx

    from apps.channels.providers.http import use_transport

    def down(request):
        raise httpx.ConnectError("down")

    with (
        override_settings(ZALO_CHANNEL_BACKEND="real"),
        use_transport(httpx.MockTransport(down)),
    ):
        assert control.keep_session(live) == "unreachable"
    live.refresh_from_db()
    assert live.status == Channel.Status.ACTIVE


def test_sidecar_down_alert_is_loud_once_then_quiet(enabled, live, caplog):
    import logging

    import httpx

    from apps.channels.providers.http import use_transport

    def down(request):
        raise httpx.ConnectError("down")

    with (
        override_settings(ZALO_CHANNEL_BACKEND="real"),
        use_transport(httpx.MockTransport(down)),
        caplog.at_level(logging.WARNING),
    ):
        control.keep_session(live)
        control.keep_session(live)
    levels = [r.levelno for r in caplog.records if "sidecar unreachable" in r.getMessage()]
    assert levels == [logging.ERROR, logging.WARNING]


def test_sidecar_typing_is_best_effort(sidecar, live):
    SidecarAdapter().typing(live, "u1")  # unknown route on the fake: ignored
    assert sidecar.calls[-1] == ("POST", f"/v1/sessions/{live.webhook_key}/typing")
    FakePersonalAdapter().typing(live, "u1")  # base no-op

    def down(request):
        raise httpx.ConnectError("down")

    with use_transport(httpx.MockTransport(down)):
        SidecarAdapter().typing(live, "u1")  # unreachable: swallowed


def test_resume_after_auto_stop_reattaches_session_at_once(
    enabled, client_a, live, django_capture_on_commit_callbacks
):
    """Field case 2026-11-29: the channel auto-stopped (1006) before the fix; the owner resumes
    it from the app and the session must come back without waiting or a QR scan."""
    control.auto_stop(live, "disconnected", "listener closed (1006)")
    with django_capture_on_commit_callbacks(execute=True):
        response = client_a.post(
            f"/api/personal-channels/{live.pk}/resume/", {"restriction_reviewed": True}, "json"
        )
    assert response.status_code == 200, response.json()
    live.refresh_from_db()
    assert live.status == Channel.Status.ACTIVE and live.mode == "auto"
    assert FakePersonalAdapter.live == {live.pk}


def test_connect_screen_flow_for_a_new_customer_owner(enabled, client_a, tenant_a):
    """The exact API sequence the "Kết nối kênh Zalo" screen runs, from no channel to active."""
    created = client_a.post(
        "/api/channels/", {"channel_type": "zalo_personal", "name": "Zalo bán hàng"}, "json"
    )
    assert created.status_code == 201, created.json()
    channel_id = created.json()["id"]
    assert created.json()["mode"] == "assist"  # never auto before the risk statement is signed
    assert created.json()["status"] == "disconnected"
    stmt = client_a.get(f"/api/channels/{channel_id}/risk-statement/").json()
    signed = client_a.post(
        f"/api/channels/{channel_id}/acknowledge-risk/",
        {
            "full_name": "Nguyễn Văn A",
            "statement_version": stmt["statement_version"],
            "accepted": True,
        },
        "json",
    )
    assert signed.status_code == 201 and signed.json()["risk_acknowledged"] is True
    login_id = client_a.post(f"/api/personal-channels/{channel_id}/login/start/").json()["login_id"]
    status_url = f"/api/personal-channels/{channel_id}/login/status/"
    states = [client_a.post(status_url, {"login_id": login_id}, "json").json()["state"]]
    states.append(client_a.post(status_url, {"login_id": login_id}, "json").json()["state"])
    assert states == ["scanned", "confirmed"]
    assert client_a.get(f"/api/channels/{channel_id}/").json()["status"] == "active"


@pytest.mark.parametrize(
    "msg_type,attachment,expected_type,expected_content",
    [
        (
            "chat.photo",
            {"href": "https://f1.photo.talk.zdn.vn/a.jpg", "title": "nè"},
            "image",
            "nè",
        ),
        ("chat.video.msg", {"href": "https://v.zdn.vn/a.mp4"}, "video", ""),
        ("chat.sticker", None, "sticker", ""),
        ("chat.voice", {"href": "https://v.zdn.vn/a.aac"}, "audio", ""),
        (
            "chat.recommended",
            {"title": "Bài báo", "href": "https://vnexpress.net/x"},
            "text",
            "Bài báo https://vnexpress.net/x",
        ),
        ("chat.something.new", None, "other", ""),
    ],
)
def test_non_text_messages_keep_their_type_and_links(
    enabled,
    client,
    live,
    django_capture_on_commit_callbacks,
    msg_type,
    attachment,
    expected_type,
    expected_content,
):
    event = message_event("p1", text=None, msg_type=msg_type, attachment=attachment)
    with django_capture_on_commit_callbacks(execute=True):
        post_event(client, live, event)
    message = Message.objects.get(zalo_message_id="p1")
    assert message.message_type == expected_type
    assert message.content == expected_content
    if attachment and attachment.get("href"):
        assert message.attachment["href"] == attachment["href"]


def test_attachment_drops_unsafe_links(enabled, client, live, django_capture_on_commit_callbacks):
    attachment = {"href": "file:///etc/passwd", "thumb": "https://a.zdn.vn/t.jpg", "x": "y"}
    event = message_event("p2", text=None, msg_type="chat.photo", attachment=attachment)
    with django_capture_on_commit_callbacks(execute=True):
        post_event(client, live, event)
    assert Message.objects.get(zalo_message_id="p2").attachment == {
        "thumb": "https://a.zdn.vn/t.jpg"
    }


def test_sidecar_reactions_and_stickers(sidecar, live):
    adapter = SidecarAdapter()
    assert adapter.react(live, "u1", "10", "20", "/-heart") is True
    assert adapter.react(live, "u1", "10", "20", ":>") is False
    assert adapter.send_sticker(live, "u1", "haha") == "s1"
    assert adapter.send_sticker(live, "u1", "none") == ""
    assert FakePersonalAdapter().react(live, "u1", "1", "2", "/-heart") is True

    def down(request):
        raise httpx.ConnectError("down")

    with use_transport(httpx.MockTransport(down)):
        assert adapter.react(live, "u1", "10", "20", "/-heart") is False
        assert adapter.send_sticker(live, "u1", "haha") == ""


def test_base_adapter_has_no_reactions_or_stickers(live):
    from apps.channels.providers.personal_unofficial.adapter import PersonalSessionAdapter

    assert PersonalSessionAdapter.react(None, live, "u", "1", "2", "/-heart") is False
    assert PersonalSessionAdapter.send_sticker(None, live, "u", "haha") == ""


def test_inbound_keeps_the_cli_message_id(
    enabled, client, live, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        post_event(client, live, message_event("c1", cli_msg_id="555"))
    assert Message.objects.get(zalo_message_id="c1").zalo_cli_message_id == "555"


# --- notices to the account's own Zalo (CRS lead alerts, 06/12/2026) ----------------------


def test_owner_notice_goes_to_the_owners_other_account_only(enabled, live):
    main = ChannelFactory(
        tenant=live.tenant, channel_type="zalo_personal", config={"zalo_account_id": "main-1"}
    )
    ChannelFactory(channel_type="zalo_personal", config={"zalo_account_id": "stranger"})
    provider = get_provider(live)
    assert provider.send_owner_notice("main-1", "🔔 Lead mới").ok
    assert FakePersonalAdapter.sent[-1] == (live.pk, "main-1", "🔔 Lead mới")
    # Never to itself (Zalo refuses it), another tenant's account or a contact.
    for recipient in ("fake-zalo-account-1", "stranger", "someone", ""):
        assert provider.send_owner_notice(recipient, "x").error == "not_owner_account"
    with override_settings(ZALO_PERSONAL_EMERGENCY_STOP=True):
        assert provider.send_owner_notice("main-1", "x").error.startswith("guard:global_stop")
    main.delete()


def test_owner_notice_to_owner_seen_as_a_contact(enabled, live):
    """Zalo shows the owner's main account to this one under another id (a contact)."""
    owner = ContactFactory(channel=live, zalo_user_id="owner-as-seen", has_messaged_first=True)
    provider = get_provider(live)
    # Only when the owner configured it (CRS settings), and no reply window applies.
    assert provider.send_owner_notice("owner-as-seen", "x").error == "not_owner_account"
    assert provider.send_owner_notice("owner-as-seen", "🔔", configured=True).ok
    owner.has_messaged_first = False
    owner.save()
    result = provider.send_owner_notice("owner-as-seen", "x", configured=True)
    assert result.error == "not_owner_account"


def test_owner_notice_restriction_and_errors(enabled, live):
    ChannelFactory(
        tenant=live.tenant, channel_type="zalo_personal", config={"zalo_account_id": "main-1"}
    )
    FakePersonalAdapter._script = ["error"]
    assert get_provider(live).send_owner_notice("main-1", "x").error == "fake send error"
    FakePersonalAdapter._script = ["blocked"]
    assert get_provider(live).send_owner_notice("main-1", "x").error == "restricted:blocked"
    live.refresh_from_db()
    assert live.status == Channel.Status.RESTRICTED


def test_own_notes_thread_is_not_a_chat(enabled, live):
    payload = {
        "type": "message",
        "message": {"msg_id": "m1", "thread_id": "fake-zalo-account-1", "text": "🔔 Lead mới"},
    }
    assert get_provider(live).parse_events(payload) == []


# --- 15/12/2026: catch-up after a reconnect ------------------------------------------------


def _catchup_payload(ts_ms, *, catchup=True, msg_id="m-catchup"):
    message = {
        "thread_id": "u-khach",
        "thread_type": "user",
        "from_id": "u-khach",
        "from_name": "Khách",
        "msg_id": msg_id,
        "text": "Tôi quan tâm học AI",
        "ts": ts_ms,
        "is_self": False,
    }
    if catchup:
        message["catchup"] = True
    return {"type": "message", "event_id": f"k:{msg_id}", "message": message}


def test_catchup_message_after_login_is_kept(enabled, live):
    from datetime import timedelta

    from django.utils import timezone

    live.connected_at = timezone.now() - timedelta(days=1)
    live.save()
    sent = int((timezone.now() - timedelta(minutes=30)).timestamp() * 1000)
    events = get_provider(live).parse_events(_catchup_payload(sent))
    assert len(events) == 1
    assert events[0].message.text == "Tôi quan tâm học AI"
    assert events[0].dedupe_key == "m-catchup"  # same id as the live push: never answered twice


def test_catchup_never_brings_back_history_from_before_the_login(enabled, live):
    from datetime import timedelta

    from django.utils import timezone

    live.connected_at = timezone.now()
    live.save()
    sent = int((timezone.now() - timedelta(minutes=30)).timestamp() * 1000)
    assert get_provider(live).parse_events(_catchup_payload(sent)) == []
    # A live push with the same age is unaffected (only catch-up is filtered).
    assert len(get_provider(live).parse_events(_catchup_payload(sent, catchup=False))) == 1
