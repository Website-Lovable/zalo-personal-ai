"""07/12/2026 owner: "AI - Trợ lý Thầy Sơn" must consult and sell well: find the pain and the
need, handle objections, close on a next step and get the customer to leave their need and
phone number willingly, within Quy chế v3 (price ranges from the profile only, no invented
figures, discounts and commitments go to the owner, no pressure, no manipulation)."""

import pytest

from apps.ai_engine.models import OwnerProfile
from apps.ai_engine.prompt import build_stable_prompt, build_volatile_prompt, sales_stage
from apps.memory.services import MemoryContext
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory

pytestmark = pytest.mark.django_db

NAME = "AI - Trợ lý Thầy Sơn"


@pytest.fixture
def consult_channel(tenant_a):
    return ChannelFactory(
        tenant=tenant_a,
        channel_type="zalo_personal",
        config={"speak_as": "consultant", "assistant_name": NAME},
    )


def _conv(channel, *messages):
    conv = ConversationFactory(contact=ContactFactory(channel=channel), channel=channel)
    for direction, text in messages:
        MessageFactory(conversation=conv, content=text, direction=direction)
    return conv


def test_sales_rules_only_on_consultant_channel(tenant_a, consult_channel):
    OwnerProfile.objects.create(tenant=tenant_a, owner_name="Nguyễn Thế Sơn")
    consultant = build_stable_prompt(tenant_a, consult_channel)
    owner = build_stable_prompt(tenant_a, ChannelFactory(tenant=tenant_a))
    for phrase in (
        "consult like a trusted adviser, not a pushy seller",
        "Ask at most one question per message",
        "Mirror the pain back in the customer's own words",
        "Give before you ask",
        "Talk value, not discounts",
        "Watch for buying signals",
        "Phone number, only willingly",
        "Never make help depend on a phone number",
        "No manipulation",
    ):
        assert phrase in consultant
        assert phrase not in owner


def test_owner_title_follows_the_assistant_name(tenant_a):
    channel = ChannelFactory(
        tenant=tenant_a,
        config={"speak_as": "consultant", "assistant_name": "AI - Trợ lý Cô Lan"},
    )
    prompt = build_stable_prompt(tenant_a, channel)
    assert "Anh/Chị muốn Cô Lan gọi tư vấn trực tiếp" in prompt
    assert "Thầy Sơn" not in prompt


def test_no_hint_before_any_phone_talk(consult_channel):
    conv = _conv(consult_channel, ("inbound", "Bên bạn có đào tạo AI cho giáo viên không?"))
    assert sales_stage(conv) == ""
    assert "Sales:" not in build_volatile_prompt(conv, MemoryContext())


def test_phone_already_left_is_not_asked_again(consult_channel):
    conv = _conv(
        consult_channel,
        ("inbound", "Trường mình 100 giáo viên, số mình 0912 345 678 nhé"),
    )
    volatile = build_volatile_prompt(conv, MemoryContext())
    assert "Sales: the customer already left a phone number" in volatile


def test_asked_once_without_answer_means_stop_asking(consult_channel):
    conv = _conv(
        consult_channel,
        ("inbound", "Cho mình hỏi về khoá học AI"),
        ("outbound", "Anh/Chị để lại số điện thoại để Thầy Sơn tư vấn kỹ hơn nhé?"),
        ("inbound", "Thôi cứ nhắn ở đây đi"),
    )
    assert "you already asked for a phone number once" in sales_stage(conv)


def test_owner_channel_and_family_get_no_sales_hint(tenant_a, consult_channel):
    main = ChannelFactory(tenant=tenant_a)
    assert sales_stage(_conv(main, ("inbound", "số mình 0912345678"))) == ""
    family = _conv(
        consult_channel,
        ("inbound", "Con gái iu ơi, mẹ gửi số cô hiệu trưởng 0912345678"),
    )
    assert sales_stage(family) == ""
