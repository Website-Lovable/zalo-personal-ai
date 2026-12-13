"""V6.0 phase 3: leads, contact groups, AI library, global search, monthly value + email.

Every endpoint has a cross-tenant check (CLAUDE.md rule 1).
"""

from datetime import date, timedelta
from unittest import mock

import pytest
from django.core import mail
from django.test import override_settings
from django.utils import timezone

from apps.ai_engine.models import AIReplyLog
from apps.dashboard import tasks, value
from apps.design.models import DesignImage
from apps.groups.models import ZaloGroup
from apps.integrations.crs.models import CRSLead
from apps.music.models import Song
from common.models import AuditLog
from conftest import auth_client
from tests.factories import (
    ChannelFactory,
    ContactFactory,
    ContactGroupFactory,
    ConversationFactory,
    MessageFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


def _lead(conversation, **kw):
    defaults = {
        "phone": "0912345678",
        "full_name": "Chị Lan",
        "need_group": "Khóa AI cho doanh nghiệp",
        "source": "Zalo cá nhân",
        "captured_at": timezone.now(),
    }
    return CRSLead.objects.create(
        tenant=conversation.tenant,
        conversation=conversation,
        contact=conversation.contact,
        channel=conversation.channel,
        **(defaults | kw),
    )


@pytest.fixture
def conv_a(tenant_a):
    contact = ContactFactory(channel=ChannelFactory(tenant=tenant_a), display_name="Chị Lan A")
    return ConversationFactory(contact=contact)


@pytest.fixture
def conv_b(tenant_b):
    contact = ContactFactory(channel=ChannelFactory(tenant=tenant_b), display_name="Chị Lan B")
    return ConversationFactory(contact=contact)


# --- Leads -------------------------------------------------------------------------------


def test_leads_list_counts_search_and_isolation(client_a, client_b, conv_a, conv_b):
    _lead(conv_a, status="sent", call_now=True)
    _lead(conv_a, phone="0987000111", full_name="Anh Hùng", status="failed")
    other = _lead(conv_b, phone="0912999888")
    data = client_a.get("/api/leads/").json()
    assert data["count"] == 2
    assert {r["contact_name"] for r in data["results"]} == {"Chị Lan A"}
    assert "transcript" not in data["results"][0]
    counts = client_a.get("/api/leads/counts/").json()
    assert counts["all"] == 2 and counts["sent"] == 1 and counts["failed"] == 1
    assert counts["call_now"] == 1 and counts["held"] == 0
    assert client_a.get("/api/leads/?status=failed").json()["count"] == 1
    assert client_a.get("/api/leads/?call_now=true").json()["count"] == 1
    assert client_a.get("/api/leads/?search=0987").json()["count"] == 1
    assert client_a.get(f"/api/leads/{other.pk}/").status_code == 404
    assert client_b.get("/api/leads/counts/").json()["all"] == 1


def test_leads_hidden_from_viewer_and_no_writes(tenant_a, client_a, conv_a):
    _lead(conv_a)
    viewer = auth_client(UserFactory(tenant=tenant_a, role="viewer"))
    assert viewer.get("/api/leads/").status_code == 403
    staff = auth_client(UserFactory(tenant=tenant_a, role="staff"))
    assert staff.get("/api/leads/").status_code == 200
    assert client_a.post("/api/leads/", {"phone": "1"}, format="json").status_code == 405


def test_lead_retry(tenant_a, client_a, client_b, conv_a):
    held = _lead(conv_a, status="held", last_error="crs_disabled", attempts=1)
    sent = _lead(conv_a, phone="0900000002", status="sent")
    staff = auth_client(UserFactory(tenant=tenant_a, role="staff"))
    assert staff.post(f"/api/leads/{held.pk}/retry/").status_code == 403
    assert client_b.post(f"/api/leads/{held.pk}/retry/").status_code == 404
    assert client_a.post(f"/api/leads/{sent.pk}/retry/").status_code == 400
    with mock.patch("apps.integrations.crs.services._enqueue") as enqueue:
        res = client_a.post(f"/api/leads/{held.pk}/retry/")
    assert res.status_code == 200 and res.json()["status"] == "pending"
    enqueue.assert_called_once_with(held.pk)
    held.refresh_from_db()
    assert held.attempts == 0 and held.last_error == ""
    assert AuditLog.objects.filter(action="crs.lead_retry").exists()


# --- Contact groups ----------------------------------------------------------------------


def test_contact_group_members(tenant_a, client_a, client_b, conv_a, conv_b):
    group = ContactGroupFactory(tenant=tenant_a, name="Gia đình")
    me = conv_a.contact
    stranger = conv_b.contact
    url = f"/api/contact-groups/{group.pk}/members/"
    assert client_a.post(url, {"add": [me.pk]}, format="json").json()["count"] == 1
    assert client_a.get("/api/contact-groups/").json()["results"][0]["member_count"] == 1
    # another tenant's contact cannot be added, and the other tenant cannot see the group
    assert client_a.post(url, {"add": [stranger.pk]}, format="json").status_code == 400
    assert client_b.post(url, {"add": [stranger.pk]}, format="json").status_code == 404
    assert client_a.post(url, {"add": "x"}, format="json").status_code == 400
    r = client_a.get(url + "?q=lan")
    assert r.json()["count"] == 1
    viewer = auth_client(UserFactory(tenant=tenant_a, role="viewer"))
    assert viewer.get(url).status_code == 200
    assert viewer.post(url, {"remove": [me.pk]}, format="json").status_code == 403
    assert client_a.post(url, {"remove": [me.pk]}, format="json").json()["count"] == 0
    assert AuditLog.objects.filter(action="contact_group.members_changed").count() == 2
    assert client_a.get("/api/contact-groups/?search=gia").json()["count"] == 1


# --- Library -----------------------------------------------------------------------------


def test_library_images_and_songs(client_a, client_b, conv_a, conv_b):
    img = DesignImage.objects.create(
        tenant=conv_a.tenant,
        conversation=conv_a,
        kind="card",
        title="Thiệp 20/11",
        status="sent",
        image=b"\xff\xd8jpeg",
    )
    old = DesignImage.objects.create(
        tenant=conv_a.tenant, conversation=conv_a, kind="poem", title="Cũ", status="sent"
    )
    other = DesignImage.objects.create(
        tenant=conv_b.tenant, conversation=conv_b, kind="card", status="sent", image=b"x"
    )
    rows = {r["id"]: r for r in client_a.get("/api/library/images/").json()["results"]}
    assert set(rows) == {img.pk, old.pk}
    assert rows[img.pk]["has_image"] and not rows[old.pk]["has_image"]
    assert rows[img.pk]["contact_name"] == "Chị Lan A"
    res = client_a.get(f"/api/library/images/{img.pk}/file/")
    assert res.status_code == 200 and res["Content-Type"] == "image/jpeg"
    assert res.content == b"\xff\xd8jpeg"
    assert client_a.get(f"/api/library/images/{old.pk}/file/").status_code == 404
    assert client_a.get(f"/api/library/images/{other.pk}/file/").status_code == 404
    assert client_b.get(f"/api/library/images/{img.pk}/").status_code == 404
    assert client_a.get("/api/library/images/?search=20/11").json()["count"] == 1

    song = Song.objects.create(
        tenant=conv_a.tenant,
        conversation=conv_a,
        title="Ru con",
        lyrics="À ơi",
        status="sent",
        audio=b"ID3",
    )
    data = client_a.get("/api/library/songs/").json()
    assert data["count"] == 1 and data["results"][0]["has_audio"]
    res = client_a.get(f"/api/library/songs/{song.pk}/file/")
    assert res.content == b"ID3" and res["Content-Type"] == "audio/mpeg"
    assert client_b.get(f"/api/library/songs/{song.pk}/file/").status_code == 404
    assert client_b.get("/api/library/songs/").json()["count"] == 0


# --- Global search -----------------------------------------------------------------------


def test_search_finds_everything_in_own_tenant_only(tenant_a, client_a, client_b, conv_a, conv_b):
    MessageFactory(conversation=conv_a, content="Cho em hỏi học phí khóa AI ạ")
    MessageFactory(conversation=conv_b, content="học phí bên B")
    _lead(conv_a, phone="0912345678")
    _lead(conv_b, phone="0912345678", full_name="Chị Lan B")
    ContactGroupFactory(tenant=tenant_a, name="Học viên khóa AI")
    ZaloGroup.objects.create(
        tenant=tenant_a, channel=conv_a.channel, zalo_group_id="g1", name="Nhóm học viên"
    )

    d = client_a.get("/api/search/?q=học phí").json()
    assert [m["conversation"] for m in d["messages"]] == [conv_a.pk]
    assert "học phí" in d["messages"][0]["snippet"]
    d = client_a.get("/api/search/?q=Chị Lan").json()
    assert [c["name"] for c in d["contacts"]] == ["Chị Lan A"]
    assert all(lead["conversation"] == conv_a.pk for lead in d["leads"])
    for q in ("345 678", "+84 912 345", "0912345678"):
        d = client_a.get("/api/search/", {"q": q}).json()
        assert len(d["leads"]) == 1, q
    d = client_a.get("/api/search/?q=học viên").json()
    assert {g["kind"] for g in d["groups"]} == {"contact_group", "zalo_group"}
    assert client_b.get("/api/search/?q=Học viên").json()["groups"] == []
    assert client_a.get("/api/search/?q=a").json()["messages"] == []  # too short

    viewer = auth_client(UserFactory(tenant=tenant_a, role="viewer"))
    d = viewer.get("/api/search/?q=0912345678").json()
    assert d["leads"] == []  # phone numbers are for staff and above
    d = viewer.get("/api/search/?q=học viên").json()
    assert {g["kind"] for g in d["groups"]} == {"contact_group"}


# --- Monthly value + weekly email ----------------------------------------------------------


def _activity(conversation, demo=False):
    origin = "demo" if demo else "real"
    inbound = MessageFactory(conversation=conversation, data_origin=origin)
    MessageFactory(
        conversation=conversation,
        direction="outbound",
        is_ai_generated=True,
        was_approved=True,
        data_origin=origin,
    )
    AIReplyLog.objects.create(
        tenant=conversation.tenant,
        conversation=conversation,
        inbound_message=inbound,
        outcome="sent",
        confidence=0.9,
        data_origin=origin,
    )
    _lead(conversation, status="sent", data_origin=origin)
    _lead(conversation, data_origin=origin)  # same phone again: one person
    DesignImage.objects.create(
        tenant=conversation.tenant,
        conversation=conversation,
        kind="card",
        status="sent",
        data_origin=origin,
    )


@override_settings(VALUE_MINUTES_PER_AI_REPLY=3)
def test_value_counts_real_data_only(client_a, client_b, conv_a, conv_b):
    _activity(conv_a)
    _activity(conv_a, demo=True)
    _activity(conv_b)
    d = client_a.get("/api/dashboard/value/").json()
    t = d["this_month"]
    assert t["messages_in"] == 1 and t["conversations_served"] == 1
    assert t["ai_replies"] == 1 and t["approved_sent"] == 1
    assert t["leads"] == 1 and t["leads_in_crs"] == 1
    assert t["images_sent"] == 1 and t["songs_sent"] == 0
    assert t["minutes_saved"] == 6 and t["minutes_per_reply"] == 3
    assert d["last_month"]["messages_in"] == 0 and d["weekly_email"] is True
    assert client_b.get("/api/dashboard/value/").json()["this_month"]["messages_in"] == 1


def test_month_bounds():
    assert value.month_bounds(date(2026, 12, 8)) == (date(2026, 12, 1), date(2026, 12, 9))
    assert value.previous_month_bounds(date(2026, 1, 15)) == (date(2025, 12, 1), date(2026, 1, 1))


def test_weekly_email_toggle_is_owner_only(tenant_a, client_a):
    admin = auth_client(UserFactory(tenant=tenant_a, role="admin"))
    assert (
        admin.patch("/api/dashboard/value/", {"weekly_email": False}, format="json").status_code
        == 403
    )
    assert (
        client_a.patch("/api/dashboard/value/", {"weekly_email": "no"}, format="json").status_code
        == 400
    )
    res = client_a.patch("/api/dashboard/value/", {"weekly_email": False}, format="json")
    assert res.json() == {"weekly_email": False}
    tenant_a.refresh_from_db()
    assert tenant_a.settings["weekly_value_email"] is False
    assert client_a.get("/api/dashboard/value/").json()["weekly_email"] is False


@override_settings(PUBLIC_BASE_URL="https://app.example")
def test_weekly_email(tenant_a, tenant_b, owner_a, owner_b, conv_a):
    owner_a.email, owner_b.email = "a@example.com", "b@example.com"
    owner_a.save(), owner_b.save()
    _activity(conv_a)
    monday = timezone.localdate() + timedelta(days=1)  # the email covers the 7 days before
    with mock.patch.object(timezone, "localdate", return_value=monday):
        result = tasks.send_weekly_value_emails()
    assert result.get("sent") == 1 and result.get("skip:no_activity", 0) >= 1  # B is quiet
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["a@example.com"]
    body = mail.outbox[0].body
    assert "AI tự trả lời: 1 tin" in body and "https://app.example/app/#/" in body
    assert AuditLog.objects.filter(action="dashboard.weekly_value_email").count() == 1

    tenant_a.settings = {"weekly_value_email": False}
    tenant_a.save()
    assert value.send_weekly_email(tenant_a, monday) == "skip:off"
    tenant_a.settings = {}
    tenant_a.save()
    owner_a.email = ""
    owner_a.save()
    assert value.send_weekly_email(tenant_a, monday) == "skip:no_owner_email"
    # last week only: activity from 10 days ago does not count
    assert value.send_weekly_email(tenant_a, timezone.localdate() + timedelta(days=10)) == (
        "skip:no_activity"
    )


def test_weekly_email_task_survives_a_broken_tenant(tenant_a):
    with mock.patch.object(value, "send_weekly_email", side_effect=RuntimeError):
        assert tasks.send_weekly_value_emails() == {"error": 1}


def test_beat_schedule_and_csp():
    from django.conf import settings

    from apps.dashboard.views import UI_CSP, UI_PAGES

    assert "dashboard-weekly-value-email" in settings.CELERY_BEAT_SCHEDULE
    assert "customers" in UI_PAGES
    assert "media-src 'self' blob:" in UI_CSP and "blob:" in UI_CSP.split("img-src")[1]
