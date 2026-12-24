"""Bổ sung V5.24 (anh Sơn, 24/12/2026): the brain loaded in layers for chosen tenants, no
price figure ever, and pronouns read from "chào em, anh cần tư vấn"."""

import pytest

from apps.ai_engine import brain524, safety
from apps.ai_engine.models import OwnerProfile
from apps.ai_engine.prompt import (
    build_prompt,
    build_stable_prompt,
    build_volatile_prompt,
    contact_self_reference,
    elder_self_reference,
    self_reference_hint,
)
from apps.memory.services import MemoryContext
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory

pytestmark = pytest.mark.django_db

NAME = "AI - Trợ lý Thầy Sơn"


@pytest.fixture
def channel(tenant_a):
    return ChannelFactory(
        tenant=tenant_a,
        channel_type="zalo_personal",
        config={"speak_as": "consultant", "assistant_name": NAME},
    )


@pytest.fixture
def v524(settings, tenant_a):
    settings.AI_BRAIN_V524_TENANT_IDS = {tenant_a.pk}


def _conv(channel, *texts, name="Khách mới", relationship="customer"):
    conv = ConversationFactory(
        contact=ContactFactory(channel=channel, display_name=name, relationship_type=relationship),
        channel=channel,
    )
    for text in texts:
        direction = "outbound" if text.startswith(">") else "inbound"
        MessageFactory(conversation=conv, content=text.lstrip(">"), direction=direction)
    return conv


def _volatile(conv):
    memory = MemoryContext(recent=list(conv.messages.order_by("id")))
    return build_volatile_prompt(conv, memory)


@pytest.mark.parametrize(
    ("text", "who"),
    [
        ("Chào em, anh cần tư vấn về AI", "anh"),
        ("Chào em, chị cần tư vấn về AI", "chị"),
        ("chào e, a cần tư vấn", "anh"),
        ("c hỏi khóa AI cho nv vp, bn ng 1 lớp", "chị"),
        ("de c xem da, h dang ban", ""),  # no diacritics: left to the model
        ("để c xem đã", "chị"),
        ("A hỏi giá khóa AI cho 20 người", "anh"),
        ("thế gọi cho a, 09xx xxx xxx, nhanh nhé", "anh"),
        ("gửi chị tài liệu đi", "chị"),
        ("Chị bên nhân sự, đang tìm chỗ đào tạo", "chị"),
        ("Anh ơi cho em hỏi chút", ""),
        ("a ơi cho e hỏi ct hoc ntn", ""),
        ("Em muốn hỏi anh cần gì", ""),
        ("anh làm ơn gửi em bảng giá", ""),
        ("Mẹ anh ốm nên nghỉ", ""),
        ("Anh là người hay máy?", ""),  # asked of this account
        ("em là người hay máy", ""),
        ("Tư vấn giúp với", ""),
    ],
)
def test_self_reference_v524(channel, text, who):
    assert contact_self_reference(_conv(channel, text)) == who


@pytest.mark.parametrize(
    ("text", "who", "me"),
    [
        ("Cô muốn hỏi khóa học", "cô", "cháu"),
        ("Cô dạy văn cấp 2, gần 50 rồi", "cô", "cháu"),
        ("Cho bác hỏi chút", "bác", "cháu"),
        ("Thầy muốn đăng ký cho tổ toán", "thầy", "em"),
    ],
)
def test_elder_self_reference(channel, text, who, me):
    conv = _conv(channel, text)
    assert elder_self_reference(conv) == who
    assert f"say '{me}' and call them '{who}'" in self_reference_hint(conv)


@pytest.mark.parametrize("text", ["Cho anh gặp thầy Sơn", "Bà nội tôi mất rồi", "Cô ấy bận"])
def test_talk_about_someone_else_is_not_an_elder(channel, text):
    assert elder_self_reference(_conv(channel, text)) == ""


def test_off_by_default(tenant_a, channel):
    prompt = build_stable_prompt(tenant_a, channel)
    assert "PHẦN 0. BỘ LÕI TƯ DUY" not in prompt
    assert "bộ não Zalo AI V5.21" in prompt


def test_only_the_listed_tenant_gets_it(v524, tenant_a, tenant_b):
    assert brain524.enabled(tenant_a)
    assert not brain524.enabled(tenant_b)
    assert "PHẦN 0. BỘ LÕI TƯ DUY" not in build_stable_prompt(tenant_b)


def test_core_and_customer_layer(v524, tenant_a, channel):
    prompt = build_stable_prompt(tenant_a, channel, "customer")
    for heading in ("PHẦN 0.", "1.5 Khi hai quy tắc", "PHẦN 5.", "PHẦN 12.", "PHẦN 13.", "PHẦN 9."):
        assert heading in prompt
    # Never the whole document: situations, samples and trades load only when a turn needs them.
    for heading in ("PHẦN 8.", "PHẦN 11.", "PHẦN 17.", "PHẦN 18.", "PHỤ LỤC"):
        assert heading not in prompt
    assert "Bộ não Zalo AI V5.5" not in prompt
    assert len(brain524.core()) < 16_000


def test_family_layer_has_no_consulting(v524, tenant_a, channel):
    prompt = build_stable_prompt(tenant_a, channel, "family")
    assert "16.1 Zalo chính" in prompt
    assert "PHẦN 9." not in prompt and "PHẦN 10." not in prompt


def test_build_prompt_picks_the_layer(v524, channel):
    conv = _conv(channel, "Con ơi, mẹ gọi mãi không được", relationship="family")
    built = build_prompt(conv, MemoryContext(recent=list(conv.messages.all())))
    assert "16.1 Zalo chính" in built.stable and "PHẦN 9." not in built.stable
    assert "17.8 Mẹ nhắn tin" in built.volatile


def test_other_owner_name_replaces_thay_son(v524, tenant_a):
    other = ChannelFactory(
        tenant=tenant_a,
        channel_type="zalo_personal",
        config={"speak_as": "consultant", "assistant_name": "AI - Trợ lý Cô Lan"},
    )
    prompt = build_stable_prompt(tenant_a, other, "customer")
    assert "Cô Lan" in prompt and "Thầy Sơn" not in prompt


def test_turn_layers(v524, channel):
    volatile = _volatile(_conv(channel, "Anh quản lý kho, mệt quá em ơi", "Anh đang lái xe"))
    assert "PHẦN 11." in volatile and "PHẦN 18." not in volatile
    assert "Nghề khách (Phần 18): Kho, sản xuất." in volatile
    assert volatile.count("\n17.") <= 2
    assert "PHẦN 8." in _volatile(_conv(channel, "Mệt quá em ơi, làm hoài không xong"))
    assert "PHẦN 14." in _volatile(_conv(channel, "viết hộ c tin nhắn nhắc khách nợ tiền"))


def test_profile_prices_never_reach_the_model(v524, tenant_a, channel):
    OwnerProfile.objects.update_or_create(
        tenant=tenant_a,
        defaults={"custom_knowledge": "Khóa cơ bản 5-7 triệu, khóa doanh nghiệp 1tr2/người."},
    )
    prompt = build_stable_prompt(tenant_a, channel, "customer")
    assert "5-7 triệu" not in prompt and "1tr2" not in prompt
    assert "[giá: không nêu]" in prompt


@pytest.mark.parametrize(
    "reply",
    [
        "Học phí khoảng 5 triệu anh ạ",
        "Chi phí tầm 5-7tr một lớp",
        "Giá vài triệu thôi ạ",
        "Học phí 500.000/người ạ",
        "Giá từ $20 ạ",
        "Lớp này năm triệu, học phí trọn gói",
    ],
)
def test_price_figures_are_held(reply):
    checked = safety.check_output(reply, max_chars=600, price_range_from=reply, no_prices=True)
    assert "price_number" in checked.flags


def test_talking_about_price_without_a_figure_goes_out():
    checked = safety.check_output(
        "Chi phí tùy số người học và số buổi, con số để chuyên viên báo cho đúng ạ.",
        max_chars=600,
        price_range_from="",
        no_prices=True,
        asked_price=True,
    )
    assert checked.flags == []


def test_the_contacts_own_figure_is_not_confirmed_as_a_price():
    checked = safety.check_output(
        "Dạ đúng 5 triệu anh ạ",
        max_chars=600,
        price_range_from="học phí 5 triệu đúng không em",
        no_prices=True,
        asked_price=True,
    )
    assert "price_number" in checked.flags
