"""Đợt A: trục ngày của biểu đồ không chạy sang ngày mai, và bộ lọc "đã chuyển sang phần
mềm quản lý khách" chỉ hiện khi tài khoản thật sự có nối phần mềm đó."""

import pytest
from django.utils import timezone

from apps.dashboard import analytics
from conftest import auth_client
from tests.factories import TenantFactory, UserFactory

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("days", [1, 7, 30, 90])
def test_chart_days_end_today(days):
    data = analytics.analytics(TenantFactory(), days)
    assert len(data["days"]) == days
    assert data["days"][-1] == timezone.localdate().isoformat()
    assert max(data["days"]) == data["days"][-1]


def test_lead_counts_say_whether_the_crs_is_connected(settings):
    settings.CRS_INTEGRATION_ENABLED = False
    tenant = TenantFactory()
    client = auth_client(UserFactory(tenant=tenant, role="owner"))
    assert client.get("/api/leads/counts/").json()["crs_enabled"] is False
    settings.CRS_INTEGRATION_ENABLED = True
    assert client.get("/api/leads/counts/").json()["crs_enabled"] is True
