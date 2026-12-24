import pytest
from django.utils import timezone

from apps.groups.models import GroupMessage, GroupReplyDraft, GroupStatus, ZaloGroup
from tests.factories import ChannelFactory

pytestmark = pytest.mark.django_db


def _group(tenant, **kwargs):
    channel = kwargs.pop("channel", None) or ChannelFactory(
        tenant=tenant, channel_type="zalo_personal"
    )
    defaults = {
        "tenant": tenant,
        "channel": channel,
        "zalo_group_id": kwargs.pop("zalo_group_id", "g1"),
        "status": GroupStatus.OFF,
    }
    defaults.update(kwargs)
    return ZaloGroup.objects.create(**defaults)


_seq = iter(range(1, 10_000))


def _draft(group, **kwargs):
    n = next(_seq)
    message = GroupMessage.objects.create(
        tenant=group.tenant,
        group=group,
        direction=GroupMessage.Direction.INBOUND,
        zalo_msg_id=f"m{n}",
        text="Học phí bao nhiêu ạ?",
        mentions_me=True,
        idempotency_key=f"test:{group.pk}:trigger:{n}",
        zalo_timestamp=timezone.now(),
    )
    defaults = {
        "tenant": group.tenant,
        "group": group,
        "trigger_message": message,
        "draft_text": "Học phí là 2 triệu em nhé.",
    }
    defaults.update(kwargs)
    return GroupReplyDraft.objects.create(**defaults)


def test_groups_are_tenant_scoped(client_a, client_b, tenant_a, tenant_b):
    _group(tenant_a)
    _group(tenant_b)
    assert client_a.get("/api/groups/").json()["count"] == 1
    assert client_b.get("/api/groups/").json()["count"] == 1


def test_groups_can_be_searched_by_name_or_zalo_id(client_a, tenant_a):
    _group(tenant_a, zalo_group_id="g1", name="Lớp AI K1")
    _group(tenant_a, zalo_group_id="g2", name="Lớp Marketing K2")
    by_name = client_a.get("/api/groups/?search=Marketing").json()
    assert [g["zalo_group_id"] for g in by_name["results"]] == ["g2"]
    by_id = client_a.get("/api/groups/?search=g1").json()
    assert [g["zalo_group_id"] for g in by_id["results"]] == ["g1"]


def test_group_search_ignores_vietnamese_accents(client_a, tenant_a):
    """Chủ tài khoản gõ không dấu ("hoc vien") vẫn phải ra nhóm có dấu."""
    _group(tenant_a, zalo_group_id="g1", name="Nhóm chăm sóc học viên K12")
    _group(tenant_a, zalo_group_id="g2", name="Khách hàng thân thiết")
    plain = client_a.get("/api/groups/?search=hoc vien").json()
    assert [g["zalo_group_id"] for g in plain["results"]] == ["g1"]
    # Gõ có dấu, chữ hoa, và chỉ một phần tên cũng phải khớp như cũ.
    assert client_a.get("/api/groups/?search=HỌC VIÊN").json()["count"] == 1
    assert client_a.get("/api/groups/?search=than thiet").json()["count"] == 1
    assert client_a.get("/api/groups/?search=khong co nhom nay").json()["count"] == 0


def test_group_search_stays_inside_the_tenant(client_a, client_b, tenant_a, tenant_b):
    _group(tenant_a, zalo_group_id="ga", name="Nhóm học viên của A")
    _group(tenant_b, zalo_group_id="gb", name="Nhóm học viên của B")
    assert [
        g["zalo_group_id"] for g in client_a.get("/api/groups/?search=hoc vien").json()["results"]
    ] == ["ga"]
    assert [
        g["zalo_group_id"] for g in client_b.get("/api/groups/?search=hoc vien").json()["results"]
    ] == ["gb"]


def test_enable_turns_a_group_active_and_stamps_who(client_a, tenant_a, owner_a):
    group = _group(tenant_a)
    response = client_a.post(f"/api/groups/{group.pk}/enable/")
    assert response.status_code == 200, response.json()
    group.refresh_from_db()
    assert group.status == GroupStatus.ACTIVE
    assert group.enabled_by_id == owner_a.pk
    assert group.enabled_at is not None


def test_enable_is_blocked_past_the_plan_limit(client_a, tenant_a):
    tenant_a.subscription_tier = "basic"
    tenant_a.save(update_fields=["subscription_tier"])
    first = _group(tenant_a, zalo_group_id="g1")
    second = _group(tenant_a, zalo_group_id="g2")
    assert client_a.post(f"/api/groups/{first.pk}/enable/").status_code == 200
    response = client_a.post(f"/api/groups/{second.pk}/enable/")
    assert response.status_code == 400
    second.refresh_from_db()
    assert second.status == GroupStatus.OFF


def test_auto_send_toggles_on_an_active_group(client_a, tenant_a):
    group = _group(tenant_a, status=GroupStatus.ACTIVE)
    response = client_a.post(f"/api/groups/{group.pk}/auto-send/")
    assert response.status_code == 200, response.json()
    group.refresh_from_db()
    assert group.auto_send is True
    response = client_a.post(f"/api/groups/{group.pk}/auto-send/")
    assert response.status_code == 200
    group.refresh_from_db()
    assert group.auto_send is False


def test_auto_send_requires_an_active_group(client_a, tenant_a):
    group = _group(tenant_a, status=GroupStatus.OFF)
    response = client_a.post(f"/api/groups/{group.pk}/auto-send/")
    assert response.status_code == 400
    group.refresh_from_db()
    assert group.auto_send is False


def test_auto_send_requires_owner_role(tenant_a, admin_a):
    from conftest import auth_client

    group = _group(tenant_a, status=GroupStatus.ACTIVE)
    client = auth_client(admin_a)
    assert client.post(f"/api/groups/{group.pk}/auto-send/").status_code == 403


def test_disable_turns_off_auto_send(client_a, tenant_a):
    group = _group(tenant_a, status=GroupStatus.ACTIVE, auto_send=True)
    response = client_a.post(f"/api/groups/{group.pk}/disable/")
    assert response.status_code == 200
    group.refresh_from_db()
    assert group.auto_send is False


def test_enable_requires_owner_role(tenant_a, admin_a):
    from conftest import auth_client

    group = _group(tenant_a)
    client = auth_client(admin_a)
    assert client.post(f"/api/groups/{group.pk}/enable/").status_code == 403


def test_disable_pauses_an_active_group(client_a, tenant_a):
    group = _group(tenant_a, status=GroupStatus.ACTIVE)
    response = client_a.post(f"/api/groups/{group.pk}/disable/")
    assert response.status_code == 200
    group.refresh_from_db()
    assert group.status == GroupStatus.PAUSED


def test_group_messages_lists_recent_messages(client_a, tenant_a):
    group = _group(tenant_a, status=GroupStatus.ACTIVE)
    GroupMessage.objects.create(
        tenant=tenant_a,
        group=group,
        direction=GroupMessage.Direction.INBOUND,
        text="Chào thầy",
        idempotency_key="test:1",
        zalo_timestamp=timezone.now(),
    )
    response = client_a.get(f"/api/groups/{group.pk}/messages/")
    assert response.status_code == 200
    assert [m["text"] for m in response.json()] == ["Chào thầy"]


def test_drafts_are_tenant_scoped(client_a, client_b, tenant_a, tenant_b):
    _draft(_group(tenant_a, status=GroupStatus.ACTIVE))
    _draft(_group(tenant_b, status=GroupStatus.ACTIVE))
    assert client_a.get("/api/group-drafts/").json()["count"] == 1
    assert client_b.get("/api/group-drafts/").json()["count"] == 1


def test_reject_a_pending_draft(client_a, tenant_a, owner_a):
    draft = _draft(_group(tenant_a, status=GroupStatus.ACTIVE))
    response = client_a.post(f"/api/group-drafts/{draft.pk}/reject/")
    assert response.status_code == 200
    draft.refresh_from_db()
    assert draft.status == GroupReplyDraft.Status.REJECTED
    assert draft.handled_by_id == owner_a.pk


def test_cannot_reject_an_already_handled_draft(client_a, tenant_a):
    draft = _draft(_group(tenant_a, status=GroupStatus.ACTIVE), status=GroupReplyDraft.Status.SENT)
    assert client_a.post(f"/api/group-drafts/{draft.pk}/reject/").status_code == 403


def test_send_requires_text(client_a, tenant_a):
    draft = _draft(_group(tenant_a, status=GroupStatus.ACTIVE))
    response = client_a.post(f"/api/group-drafts/{draft.pk}/send/", {}, format="json")
    assert response.status_code == 400


def test_send_delivers_through_the_adapter(client_a, tenant_a):
    from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter

    FakePersonalAdapter.reset()
    group = _group(tenant_a, status=GroupStatus.ACTIVE)
    draft = _draft(group)
    response = client_a.post(
        f"/api/group-drafts/{draft.pk}/send/", {"text": "2 triệu em nhé"}, format="json"
    )
    assert response.status_code == 200, response.json()
    draft.refresh_from_db()
    assert draft.status == GroupReplyDraft.Status.SENT
    assert FakePersonalAdapter.group_sent == [
        (group.channel_id, group.zalo_group_id, "2 triệu em nhé")
    ]


def test_sync_pulls_groups_from_the_zalo_account(client_a, tenant_a):
    from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter

    FakePersonalAdapter.reset()
    channel = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal")
    FakePersonalAdapter.group_sync_results[channel.pk] = [
        {"group_id": "g1", "name": "Lớp AI K1", "member_count": 15}
    ]
    response = client_a.post("/api/groups/sync/")
    assert response.status_code == 200, response.json()
    assert [g["zalo_group_id"] for g in response.json()["groups"]] == ["g1"]
    assert response.json()["warnings"] == []
    assert ZaloGroup.objects.filter(tenant=tenant_a, zalo_group_id="g1").exists()


def test_sync_requires_a_connected_personal_channel(client_a, tenant_a):
    assert client_a.post("/api/groups/sync/").status_code == 400


def test_sync_requires_admin_role(tenant_a, viewer_a):
    from conftest import auth_client

    ChannelFactory(tenant=tenant_a, channel_type="zalo_personal")
    client = auth_client(viewer_a)
    assert client.post("/api/groups/sync/").status_code == 403


# --- Review-screen fields: which group, who asked, who sent (UI clarity) -----------------


def test_draft_names_its_target_group_and_asker(client_a, tenant_a):
    group = _group(tenant_a, name="Lớp AI K5", status=GroupStatus.ACTIVE, auto_send=True)
    _draft(group)
    row = client_a.get("/api/group-drafts/?status=pending").json()["results"][0]
    assert row["group_name"] == "Lớp AI K5"
    assert row["group_status"] == "active"
    assert row["group_auto_send"] is True
    assert row["trigger_text"] == "Học phí bao nhiêu ạ?"
    assert row["trigger_at"]
    assert row["sent_by"] == ""
    assert row["hold_reason"] == ""


def test_draft_group_name_falls_back_to_zalo_id_when_unnamed(client_a, tenant_a):
    _draft(_group(tenant_a, zalo_group_id="g-77", name=""))
    row = client_a.get("/api/group-drafts/").json()["results"][0]
    assert row["group_name"] == "Nhóm g-77"


def test_sent_draft_says_whether_auto_or_who_sent_it(client_a, tenant_a, owner_a):
    group = _group(tenant_a, name="Lớp AI K5")
    auto = _draft(group, status=GroupReplyDraft.Status.SENT, handled_at=timezone.now())
    human = _draft(
        _group(tenant_a, zalo_group_id="g2", name="Lớp B"),
        status=GroupReplyDraft.Status.SENT,
        handled_by=owner_a,
        handled_at=timezone.now(),
    )
    rows = {r["id"]: r for r in client_a.get("/api/group-drafts/?status=sent").json()["results"]}
    assert rows[auto.pk]["sent_by"] == "auto"
    assert rows[auto.pk]["handled_by_name"] == ""
    assert rows[human.pk]["sent_by"] == "human"
    assert rows[human.pk]["handled_by_name"] == (owner_a.get_full_name() or owner_a.username)


def test_draft_counts_by_status_and_group_are_tenant_scoped(client_a, client_b, tenant_a, tenant_b):
    g1 = _group(tenant_a, zalo_group_id="g1")
    g2 = _group(tenant_a, zalo_group_id="g2")
    _draft(g1)
    _draft(g2)
    _draft(g2, status=GroupReplyDraft.Status.SENT)
    _draft(_group(tenant_b, zalo_group_id="other"))
    counts = client_a.get("/api/group-drafts/counts/").json()
    assert counts["pending"] == 2 and counts["sent"] == 1 and counts["rejected"] == 0
    only_g2 = client_a.get(f"/api/group-drafts/counts/?group={g2.pk}").json()
    assert only_g2["pending"] == 1 and only_g2["sent"] == 1
    assert client_b.get("/api/group-drafts/counts/").json()["pending"] == 1
    assert client_a.get("/api/group-drafts/counts/?group=abc").status_code == 400


def test_draft_list_filters_by_group(client_a, tenant_a):
    g1 = _group(tenant_a, zalo_group_id="g1")
    g2 = _group(tenant_a, zalo_group_id="g2")
    _draft(g1)
    target = _draft(g2)
    rows = client_a.get(f"/api/group-drafts/?group={g2.pk}").json()["results"]
    assert [r["id"] for r in rows] == [target.pk]


def test_group_list_shows_pending_count_and_last_sent(client_a, tenant_a):
    group = _group(tenant_a, zalo_group_id="g1")
    idle = _group(tenant_a, zalo_group_id="g2")
    _draft(group)
    _draft(group)
    sent_at = timezone.now()
    _draft(group, status=GroupReplyDraft.Status.SENT, handled_at=sent_at)
    rows = {r["id"]: r for r in client_a.get("/api/groups/").json()["results"]}
    assert rows[group.pk]["pending_drafts"] == 2
    assert rows[group.pk]["last_sent_at"] is not None
    assert rows[idle.pk]["pending_drafts"] == 0
    assert rows[idle.pk]["last_sent_at"] is None


def test_dashboard_stats_count_pending_group_drafts(client_a, client_b, tenant_a):
    _draft(_group(tenant_a))
    assert client_a.get("/api/dashboard/stats/").json()["pending_group_drafts"] == 1
    assert client_b.get("/api/dashboard/stats/").json()["pending_group_drafts"] == 0


def test_held_auto_send_draft_exposes_why_it_was_held(client_a, tenant_a):
    group = _group(tenant_a, status=GroupStatus.ACTIVE, auto_send=True)
    _draft(group, hold_reason="Không gửi được: mất kết nối")
    row = client_a.get("/api/group-drafts/?status=pending").json()["results"][0]
    assert row["hold_reason"] == "Không gửi được: mất kết nối"


def test_owner_can_set_how_the_assistant_introduces_itself(client_a, tenant_a):
    """16/12/2026: tên trợ lý và chức danh của chủ đặt riêng cho từng nhóm."""
    group = _group(tenant_a, status=GroupStatus.ACTIVE, zalo_group_id="g-intro")

    res = client_a.patch(
        f"/api/groups/{group.id}/",
        {"assistant_name": "AI SoNai", "owner_title": "GĐKD Học Viện AI"},
        format="json",
    )

    assert res.status_code == 200
    group.refresh_from_db()
    assert group.assistant_name == "AI SoNai"
    assert group.owner_title == "GĐKD Học Viện AI"


def test_staff_cannot_change_how_the_assistant_introduces_itself(tenant_a, admin_a):
    from conftest import auth_client

    group = _group(tenant_a, status=GroupStatus.ACTIVE, zalo_group_id="g-intro-2")

    res = auth_client(admin_a).patch(
        f"/api/groups/{group.id}/", {"assistant_name": "Ai đó"}, format="json"
    )

    assert res.status_code == 403
    group.refresh_from_db()
    assert group.assistant_name == ""


def test_patch_cannot_reach_another_tenants_group(client_a, tenant_b):
    group = _group(tenant_b, status=GroupStatus.ACTIVE, zalo_group_id="g-other")

    res = client_a.patch(f"/api/groups/{group.id}/", {"assistant_name": "X"}, format="json")

    assert res.status_code == 404
    group.refresh_from_db()
    assert group.assistant_name == ""


def test_sync_without_channel_covers_every_personal_channel(client_a, tenant_a):
    from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter

    FakePersonalAdapter.reset()
    ch1 = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal")
    ch2 = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal")
    FakePersonalAdapter.group_sync_results[ch1.pk] = [{"group_id": "g1", "name": "VXS"}]
    FakePersonalAdapter.group_sync_results[ch2.pk] = [{"group_id": "g2", "name": "HAPAM"}]
    response = client_a.post("/api/groups/sync/")
    assert response.status_code == 200, response.json()
    assert {g["name"] for g in response.json()["groups"]} == {"VXS", "HAPAM"}
    assert ZaloGroup.objects.filter(tenant=tenant_a, name="HAPAM", channel=ch2).exists()


def test_sync_answers_400_with_a_reason_when_the_zalo_session_expired(client_a, tenant_a):
    """Phiên Zalo hết hiệu lực phải ra lỗi 400 có lời giải thích, không phải 500."""
    from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter

    FakePersonalAdapter.reset()
    ChannelFactory(tenant=tenant_a, channel_type="zalo_personal", name="Kênh Zalo")
    FakePersonalAdapter.restrict_next_sync("session_expired")

    response = client_a.post("/api/groups/sync/")

    assert response.status_code == 400, response.content
    assert "Quét lại mã QR" in response.json()["detail"]


def test_sync_reports_the_channel_it_could_not_read(client_a, tenant_a):
    from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter

    FakePersonalAdapter.reset()
    # The broken one is created first: channels are synced in id order and the fake's
    # scripted failure applies to the next call.
    ChannelFactory(tenant=tenant_a, channel_type="zalo_personal", name="Kênh hỏng")
    ok = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal", name="Kênh chạy được")
    FakePersonalAdapter.group_sync_results[ok.pk] = [{"group_id": "g1", "name": "VXS"}]
    FakePersonalAdapter.fail_next_sync("Tham số không hợp lệ")
    response = client_a.post("/api/groups/sync/")
    assert response.status_code == 200, response.json()
    body = response.json()
    assert [g["name"] for g in body["groups"]] == ["VXS"]
    assert len(body["warnings"]) == 1
    assert "Tham số không hợp lệ" in body["warnings"][0]
