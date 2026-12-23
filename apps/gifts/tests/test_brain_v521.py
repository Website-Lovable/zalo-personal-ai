"""V5.21 (23/12/2026): cách gọi chủ và chức danh trong nhóm có mặc định của cả tài khoản.

22/12 nhóm khách thật VXS được chào là "Trợ lý Zalo AI Son Nguyen" vì nhóm đó chưa đặt tay, mà
hệ thống không có mặc định nào cho nửa "Anh Sơn GĐKD Học Viện AI".
"""

import pytest

from apps.ai_engine.models import AIControl
from apps.groups.persona import group_intro, group_owner_name

from .test_programme import _group

pytestmark = pytest.mark.django_db


def _defaults(tenant, display="Anh Sơn", title="GĐKD Học Viện AI"):
    control = AIControl.for_tenant(tenant)
    control.assistant_name = "AI SoNai"
    control.group_owner_display = display
    control.group_owner_title = title
    control.save(
        update_fields=["assistant_name", "group_owner_display", "group_owner_title", "updated_at"]
    )
    return control


def test_a_group_with_nothing_set_takes_the_account_defaults():
    """Bật một nhóm mới mà quên đặt tay thì vẫn phải xưng đúng."""
    group = _group(assistant_name="", owner_title="", owner_display="")
    _defaults(group.tenant)

    assert group_intro(group.tenant, group) == "AI SoNai - Trợ lý Anh Sơn GĐKD Học Viện AI"


def test_a_group_that_set_its_own_name_keeps_it():
    group = _group(assistant_name="AI Riêng", owner_title="GĐ Chi nhánh", owner_display="Chị Mai")
    _defaults(group.tenant)

    assert group_intro(group.tenant, group) == "AI Riêng - Trợ lý Chị Mai GĐ Chi nhánh"


def test_each_half_falls_back_on_its_own():
    """Nhóm đặt cách gọi chủ nhưng bỏ trống chức danh: chức danh lấy theo mặc định."""
    group = _group(assistant_name="", owner_title="", owner_display="Thầy Sơn")
    _defaults(group.tenant)

    assert group_owner_name(group.tenant, group) == "Thầy Sơn GĐKD Học Viện AI"


def test_without_any_default_the_owner_profile_name_is_still_used():
    """Tài khoản chưa đặt mặc định thì giữ nguyên cách cũ, không vỡ."""
    group = _group(assistant_name="", owner_title="", owner_display="")
    control = AIControl.for_tenant(group.tenant)
    assert control.group_owner_display == ""
    assert control.group_owner_title == ""

    name = group_owner_name(group.tenant, group)
    assert name and "None" not in name


def test_the_group_default_never_touches_the_one_to_one_name(tenant_a):
    """Mặc định này CHỈ dùng trong nhóm: hồ sơ chủ và prompt 1-1 không đổi."""
    from apps.ai_engine.prompt import _owner_name, build_stable_prompt

    before = build_stable_prompt(tenant_a)
    owner_before = _owner_name(tenant_a)
    _defaults(tenant_a, display="Anh Sơn", title="GĐKD Học Viện AI")

    assert _owner_name(tenant_a) == owner_before, "tên thật của chủ phải giữ nguyên"
    after = build_stable_prompt(tenant_a)
    assert "GĐKD Học Viện AI" not in after.replace(before, ""), "không rò sang prompt 1-1"
