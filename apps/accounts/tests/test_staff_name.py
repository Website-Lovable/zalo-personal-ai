"""Đợt A: màn hình hiện tên người, không hiện tên đăng nhập thô ("thu-staff-13")."""

import pytest

from apps.accounts.models import staff_name_map
from tests.factories import TenantFactory, UserFactory

pytestmark = pytest.mark.django_db


def test_full_name_wins():
    tenant = TenantFactory()
    UserFactory(
        tenant=tenant,
        username="thu-staff-13",
        staff_ref="thu-staff-13",
        first_name="Lan",
        last_name="Nguyễn",
        role="staff",
    )
    assert staff_name_map(tenant)["thu-staff-13"] == "Lan Nguyễn"


def test_username_when_there_is_no_name():
    tenant = TenantFactory()
    UserFactory(tenant=tenant, username="nhanvien1", staff_ref="ref-1", role="staff")
    assert staff_name_map(tenant)["ref-1"] == "nhanvien1"


def test_a_ref_of_another_tenant_is_not_in_the_map():
    mine, theirs = TenantFactory(), TenantFactory()
    UserFactory(tenant=theirs, username="ben-kia", staff_ref="ref-9", role="staff")
    assert staff_name_map(mine) == {}


def test_one_query_for_the_whole_map(django_assert_num_queries):
    tenant = TenantFactory()
    for i in range(5):
        UserFactory(tenant=tenant, username=f"nv{i}", staff_ref=f"ref-{i}", role="staff")
    with django_assert_num_queries(1):
        assert len(staff_name_map(tenant)) == 5
