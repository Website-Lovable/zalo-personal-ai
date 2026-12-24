"""Một quy tắc nằm dưới quy tắc "không điều kiện" thì không bao giờ chạy.

Lỗi gốc (báo cáo chấm điểm giao diện 23/12/2026): quy tắc khách vừa tạo có ưu tiên thấp hơn
quy tắc sẵn có, mà quy tắc sẵn có lại không có điều kiện nào nên nhận mọi tin nhắn. Khách
không thấy được điều đó ở đâu cả. ``shadow_map`` nói ra, và API trả về ở trường
``shadowed_by`` để giao diện cảnh báo + đề nghị đưa quy tắc lên trên.
"""

from datetime import time

import pytest

from apps.permissions.checker import matches_everything, shadow_map
from apps.permissions.models import PermissionRule


def _rule(tenant, name, priority, **kw):
    kw.setdefault("action", "auto_reply")
    return PermissionRule.objects.create(tenant=tenant, name=name, priority=priority, **kw)


@pytest.mark.django_db
def test_unconditional_rule_hides_every_rule_below_it(tenant_a):
    top = _rule(tenant_a, "Tự trả lời mọi tin riêng", 100)
    below = _rule(tenant_a, "Khách hỏi giá cần duyệt", 10, action="need_approval")
    lower = _rule(tenant_a, "Thấp hơn nữa", 5)

    hidden = shadow_map(PermissionRule.objects.for_tenant(tenant_a))

    assert hidden == {below.pk: top.name, lower.pk: top.name}


@pytest.mark.django_db
def test_a_rule_with_conditions_hides_nothing(tenant_a):
    _rule(tenant_a, "Chỉ khi nhắc giá", 100, keyword_triggers=["giá"])
    below = _rule(tenant_a, "Quy tắc dưới", 10)

    assert shadow_map(PermissionRule.objects.for_tenant(tenant_a)) == {}
    assert below.pk not in shadow_map(PermissionRule.objects.for_tenant(tenant_a))


@pytest.mark.django_db
def test_a_switched_off_rule_hides_nothing_and_is_not_warned_about(tenant_a):
    _rule(tenant_a, "Đang tắt", 100, is_active=False)
    below = _rule(tenant_a, "Quy tắc dưới", 10)

    assert shadow_map(PermissionRule.objects.for_tenant(tenant_a)) == {}
    # The off rule is below nothing either, so it gets no warning of its own.
    assert below.pk not in shadow_map(PermissionRule.objects.for_tenant(tenant_a))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "kw,everything",
    [
        ({}, True),
        ({"relationship_type": "customer"}, False),
        ({"keyword_triggers": ["giá"]}, False),
        ({"keyword_triggers": [" "]}, True),  # blank keywords are no condition at all
        ({"time_range_start": time(8), "time_range_end": time(18)}, False),
    ],
)
def test_matches_everything(tenant_a, kw, everything):
    assert matches_everything(_rule(tenant_a, "R", 1, **kw)) is everything


@pytest.mark.django_db
def test_api_tells_the_ui_which_rule_can_never_run(client_a, tenant_a):
    top = _rule(tenant_a, "Tự trả lời mọi tin riêng", 100)
    below = _rule(tenant_a, "Khách hỏi giá cần duyệt", 10, action="need_approval")

    rows = {r["id"]: r for r in client_a.get("/api/permissions/rules/").json()["results"]}

    assert rows[below.pk]["shadowed_by"] == top.name
    assert rows[top.pk]["shadowed_by"] == ""


@pytest.mark.django_db
def test_moving_a_rule_to_the_top_clears_the_warning(client_a, tenant_a):
    _rule(tenant_a, "Tự trả lời mọi tin riêng", 100)
    below = _rule(tenant_a, "Khách hỏi giá cần duyệt", 10, action="need_approval")

    # Exactly what the "Đưa lên trên cùng" button sends.
    r = client_a.patch(
        f"/api/permissions/rules/{below.pk}/",
        {"priority": 110},
        content_type="application/json",
    )
    assert r.status_code == 200, r.content

    rows = {row["id"]: row for row in client_a.get("/api/permissions/rules/").json()["results"]}
    assert rows[below.pk]["shadowed_by"] == ""


@pytest.mark.django_db
def test_editing_a_rule_from_the_ui_dialog_saves_every_field(client_a, tenant_a):
    rule = _rule(tenant_a, "Cũ", 10)

    r = client_a.patch(
        f"/api/permissions/rules/{rule.pk}/",
        {
            "name": "Khách hỏi giá cần duyệt",
            "action": "need_approval",
            "keyword_triggers": ["giá", "báo giá"],
            "priority": 150,
            "time_range_start": "08:00",
            "time_range_end": "18:00",
        },
        content_type="application/json",
    )
    assert r.status_code == 200, r.content

    rule.refresh_from_db()
    assert rule.name == "Khách hỏi giá cần duyệt"
    assert rule.action == "need_approval"
    assert rule.keyword_triggers == ["giá", "báo giá"]
    assert rule.priority == 150
    assert (rule.time_range_start, rule.time_range_end) == (time(8), time(18))


@pytest.mark.django_db
def test_half_a_time_range_is_refused(client_a, tenant_a):
    rule = _rule(tenant_a, "Cũ", 10)
    r = client_a.patch(
        f"/api/permissions/rules/{rule.pk}/",
        {"time_range_start": "08:00", "time_range_end": None},
        content_type="application/json",
    )
    assert r.status_code == 400


@pytest.mark.django_db
def test_shadow_field_does_not_leak_across_tenants(client_a, tenant_a, tenant_b):
    _rule(tenant_b, "Quy tắc của khách khác", 999)
    mine = _rule(tenant_a, "Quy tắc của tôi", 10)

    rows = client_a.get("/api/permissions/rules/").json()["results"]

    assert [r["id"] for r in rows] == [mine.pk]
    assert rows[0]["shadowed_by"] == ""
