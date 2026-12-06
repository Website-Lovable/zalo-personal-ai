"""The assistant introduces itself by name in a group, never as a generic "chủ nhóm"."""

import pytest

from apps.ai_engine.models import AIControl, OwnerProfile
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
