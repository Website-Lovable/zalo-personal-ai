"""Bổ sung V5.8 (anh Sơn, 13/12/2026): a stranger on the consultant account is met with
"em" + "anh/chị"; once they speak of themself as "anh" the AI says "em"/"anh", as "chị" it
says "em"/"chị". The family pairing from the history still wins (V5.4)."""

import pytest

from apps.ai_engine import brain, safety
from apps.ai_engine.prompt import (
    build_stable_prompt,
    build_volatile_prompt,
    contact_self_reference,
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


def _conv(channel, *texts, name="Khách mới"):
    conv = ConversationFactory(
        contact=ContactFactory(channel=channel, display_name=name), channel=channel
    )
    for text in texts:
        direction = "outbound" if text.startswith(">") else "inbound"
        MessageFactory(conversation=conv, content=text.lstrip(">"), direction=direction)
    return conv


def test_version():
    assert brain.version_at_least("V5.8")


def test_stable_prompt_says_em_and_anh_chi(tenant_a, channel):
    prompt = build_stable_prompt(tenant_a, channel)
    assert "a stranger or a first chat gets 'em' and 'anh/chị'" in prompt
    assert f"'Dạ em là {NAME}, rất vui được trò chuyện cùng anh/chị." in prompt
    assert "Once the contact refers to themself as 'anh'" in prompt
    assert "use 'Tôi' for yourself" not in prompt
    assert "Tôi là" not in prompt


def test_first_contact_line_is_em_anh_chi(channel):
    volatile = build_volatile_prompt(
        _conv(channel, "Cho hỏi bên mình dạy AI không?"), MemoryContext()
    )
    assert (
        "First contact: nothing has been sent to this contact yet. Say 'em' and call "
        "them 'anh/chị'" in volatile
    )
    assert "'Tôi'" not in volatile.split("First contact")[1].splitlines()[0]


@pytest.mark.parametrize(
    ("texts", "who"),
    [
        (["Anh làm lĩnh vực sản xuất, đào tạo cho 20 người"], "anh"),
        (["Dạ chị muốn học AI cho cửa hàng"], "chị"),
        (["Chào bạn", "cho anh hỏi học phí"], "anh"),
        (["Anh đang tìm khóa AI.", "Cảm ơn nhé. Chị cần thêm thông tin"], "chị"),
        (["Chào em"], ""),
        (["Anh ơi cho em hỏi khóa học"], ""),  # contact calls this account "anh"
        (["Anh có khóa nào cho em không"], ""),
        (["Mình muốn tìm hiểu"], ""),
        (["Anh Sơn có đó không"], ""),
    ],
)
def test_contact_self_reference(channel, texts, who):
    assert contact_self_reference(_conv(channel, *texts)) == who


def test_latest_self_reference_wins(channel):
    conv = _conv(channel, "Anh làm bên sản xuất", ">Dạ em chào anh", "Chị vợ anh muốn học")
    # "Chị vợ anh" does not start with a self verb, so the earlier 'anh' stays.
    assert contact_self_reference(conv) == "anh"


def test_pronoun_line_after_self_reference(channel):
    conv = _conv(
        channel, "Chào bạn", ">Dạ em là AI - Trợ lý Thầy Sơn ạ", "Chị đang bán mỹ phẩm online"
    )
    volatile = build_volatile_prompt(conv, MemoryContext())
    assert "Pronouns: the contact refers to themself as 'chị'" in volatile
    assert "say 'em' and call them 'chị' in this reply and every later one" in volatile
    assert "First contact" not in volatile


def test_self_reference_on_first_message_keeps_intro(channel):
    volatile = build_volatile_prompt(_conv(channel, "Anh muốn học AI"), MemoryContext())
    assert "call them 'anh' in this reply" in volatile
    assert (
        "First contact: nothing has been sent to this contact yet. Introduce yourself" in volatile
    )
    assert "'anh/chị'" not in volatile.split("First contact")[1].splitlines()[0]


def test_family_pairing_still_wins(channel):
    conv = _conv(channel, "Mẹ đang muốn học AI con ạ", "Anh làm gì đó con")
    volatile = build_volatile_prompt(conv, MemoryContext())
    assert "Family: this contact is family" in volatile
    assert "refers to themself as" not in volatile


def test_owner_channel_has_no_self_reference_line(tenant_a):
    main = ChannelFactory(tenant=tenant_a)
    conv = _conv(main, "Anh làm lĩnh vực sản xuất")
    assert "refers to themself as" not in build_volatile_prompt(conv, MemoryContext())


def test_filter_lets_the_em_intro_through():
    intro = f"Dạ em là {NAME}, rất vui được trò chuyện cùng anh/chị. Anh/chị cần em hỗ trợ gì ạ?"
    assert safety.check_output(intro, max_chars=300, own_names=[NAME]).flags == []
    follow = (
        "Dạ em cảm ơn anh ạ. Anh đang đào tạo cho 20 người thì em gợi ý bắt đầu từ khâu báo cáo."
    )
    assert safety.check_output(follow, max_chars=300, own_names=[NAME]).flags == []
