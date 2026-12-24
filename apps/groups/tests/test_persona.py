"""The assistant introduces itself by name in a group, never as a generic "chủ nhóm"."""

import pytest

from apps.ai_engine.models import AIControl, OwnerProfile
from apps.groups.models import ZaloGroup
from apps.groups.persona import build_group_reply_prompt
from tests.factories import ChannelFactory, TenantFactory

pytestmark = pytest.mark.django_db


def test_uses_saved_assistant_name_and_owner_name():
    tenant = TenantFactory(name="Công ty test 1")
    AIControl.objects.update_or_create(
        tenant=tenant, defaults={"assistant_name": "Trợ lý AI của Thầy Sơn"}
    )
    OwnerProfile.objects.update_or_create(tenant=tenant, defaults={"owner_name": "Thầy Sơn"})
    prompt = build_group_reply_prompt(tenant, "Học phí bao nhiêu?")
    assert "Bạn là Trợ lý AI của Thầy Sơn, trợ lý công khai của Thầy Sơn" in prompt
    assert "hỏi lại Thầy Sơn" in prompt
    assert "không xin số điện thoại hay thông tin liên hệ" in prompt
    assert "Câu hỏi trong nhóm: Học phí bao nhiêu?" in prompt
    assert "Bạn là trợ lý của chủ nhóm" not in prompt


def test_falls_back_to_the_zalo_account_display_name():
    tenant = TenantFactory(name="Công ty test 1")
    ChannelFactory(
        tenant=tenant,
        channel_type="zalo_personal",
        config={"zalo_display_name": "Nguyễn Thế Sơn"},
    )
    prompt = build_group_reply_prompt(tenant, "Chào")
    assert "Bạn là Trợ lý của Nguyễn Thế Sơn, trợ lý công khai của Nguyễn Thế Sơn" in prompt


def test_group_overrides_name_and_owner_title():
    """16/12/2026: in B2B client groups the owner wants "AI SoNai - Trợ lý Anh Sơn GĐKD..."."""
    tenant = TenantFactory(name="Công ty test 1")
    AIControl.objects.update_or_create(
        tenant=tenant, defaults={"assistant_name": "AI - Trợ lý Thầy Sơn"}
    )
    OwnerProfile.objects.update_or_create(tenant=tenant, defaults={"owner_name": "Anh Sơn"})
    channel = ChannelFactory(tenant=tenant)
    group = ZaloGroup.objects.create(
        tenant=tenant,
        channel=channel,
        zalo_group_id="g-b2b",
        name="CSKH ZALO B2B",
        assistant_name="AI SoNai",
        owner_title="GĐKD Học Viện AI",
    )

    prompt = build_group_reply_prompt(tenant, "Nhóm mình có quà gì?", group)

    assert "Em là AI SoNai - Trợ lý Anh Sơn GĐKD Học Viện AI" in prompt
    assert "AI - Trợ lý Thầy Sơn" not in prompt  # 1-1 name stays out of the group
    assert "Xưng 'em', gọi người trong nhóm là 'anh chị'" in prompt


def test_group_prompt_forbids_selling_and_probing():
    """Owner 16/12/2026: only give value; no proactive consulting, no selling."""
    tenant = TenantFactory()
    prompt = build_group_reply_prompt(tenant, "Chào em")

    assert "CHỈ trao giá trị" in prompt
    assert "không tư vấn chủ động" in prompt
    assert "không chào" in prompt
    assert "không hỏi thăm để khơi gợi nhu cầu" in prompt


def test_group_owner_display_overrides_profile_name():
    """The 1-1 profile keeps the legal name; the group calls him "Anh Sơn" (seen on PC-02 16/12)."""
    tenant = TenantFactory(name="Công ty test 2")
    OwnerProfile.objects.update_or_create(tenant=tenant, defaults={"owner_name": "Nguyễn Thế Sơn"})
    channel = ChannelFactory(tenant=tenant)
    group = ZaloGroup.objects.create(
        tenant=tenant,
        channel=channel,
        zalo_group_id="g-b2b-2",
        name="CSKH ZALO B2B",
        assistant_name="AI SoNai",
        owner_display="Anh Sơn",
        owner_title="GĐKD Học Viện AI",
    )

    prompt = build_group_reply_prompt(tenant, "Em là ai?", group)

    assert "Em là AI SoNai - Trợ lý Anh Sơn GĐKD Học Viện AI" in prompt
    assert "Nguyễn Thế Sơn" not in prompt
