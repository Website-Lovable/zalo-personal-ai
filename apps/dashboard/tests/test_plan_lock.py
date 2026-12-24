"""Tính năng bị khóa theo gói phải tự giải thích được.

Lỗi gốc (báo cáo chấm điểm giao diện 23/12/2026): nút "🔒 Xuất CSV" bấm không ra gì và chỉ có
tooltip "Nâng cấp gói Pro để dùng" — điện thoại không có hover nên khách không biết vì sao
khóa hay mở khóa thế nào. Nay lý do nói đủ: tính năng gì, gói nào mở, đang ở gói nào.
"""

import pytest

from common.limits import feature_state


@pytest.mark.django_db
def test_lock_reason_names_the_feature_both_plans(tenant_a):
    lock = feature_state(tenant_a)["analytics_export"]

    assert lock["allowed"] is False
    assert lock["tier_name"] == "Base" and lock["min_tier_name"] == "Pro"
    assert "Xuất báo cáo CSV" in lock["hint"]
    assert "Pro" in lock["hint"] and "Base" in lock["hint"]


@pytest.mark.django_db
def test_lock_opens_on_an_upgrade(tenant_a):
    tenant_a.subscription_tier = "pro"
    tenant_a.save()

    lock = feature_state(tenant_a)["analytics_export"]

    assert lock["allowed"] is True and lock["tier_name"] == "Pro"


@pytest.mark.django_db
def test_refused_download_says_the_same_thing_as_the_button(client_a, tenant_a):
    r = client_a.get("/api/dashboard/analytics/export/")

    assert r.status_code == 403
    body = r.json()
    assert body["code"] == "plan_required"
    assert body["detail"] == feature_state(tenant_a)["analytics_export"]["hint"]
    assert "Base" in body["detail"]
