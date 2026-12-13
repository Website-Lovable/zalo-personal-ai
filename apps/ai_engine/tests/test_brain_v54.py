"""Bổ sung V5.4 (08/12/2026): a family pairing holds for every reply of the chat.

Incident (conversation 192 on SONNGUYEN): the father wrote "Nay bận không con?", the AI replied
"Dạ, bố cần gì cứ nhắn con nhé", then on "Học viện AI ở đâu vậy nhỉ ai là chủ tịch ..." it
switched to "mình ... Bạn" and spoke of "anh Nguyễn Thế Sơn" in the third person to him.
"""

import pytest

from apps.ai_engine import brain
from apps.ai_engine.models import AIControl
from apps.ai_engine.prompt import (
    build_stable_prompt,
    build_volatile_prompt,
    contact_group,
    family_pairing,
    family_pronouns,
    sales_stage,
)
from apps.memory.services import MemoryContext
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory

pytestmark = pytest.mark.django_db

CONSULTANT = {"speak_as": "consultant", "assistant_name": "AI - Trợ lý GĐKD Học Viện AI"}


def _chat(tenant, messages, *, name="Nguyễn Thế Sơn", config=None):
    channel = ChannelFactory(tenant=tenant, channel_type="zalo_personal", config=config or {})
    conv = ConversationFactory(contact=ContactFactory(channel=channel, display_name=name))
    for direction, text in messages:
        MessageFactory(conversation=conv, direction=direction, content=text)
    return conv


INCIDENT = [
    ("inbound", "Nay bận không con?"),
    ("outbound", "Dạ, bố cần gì cứ nhắn con nhé. Bố định hỏi con việc gì vậy ạ?"),
    ("inbound", "Học viện AI ở đâu vậy nhỉ ai là chủ tịch ai là giám đốc kinh doanh thế"),
]


def test_incident_chat_is_family(tenant_a):
    conv = _chat(tenant_a, INCIDENT)
    assert family_pairing(conv)
    hint = family_pronouns(conv)
    assert "Keep this same pairing in every reply of this chat" in hint
    assert "never call them 'bạn'" in hint
    assert "never speak of them in the third person" in hint


@pytest.mark.parametrize(
    "text",
    ["Nay bận không con?", "Con ơi, tối về ăn cơm nhé", "Ăn cơm chưa con", "Đi học về chưa con?"],
)
def test_parent_calling_account_con_is_family_on_first_message(tenant_a, text):
    assert family_pairing(_chat(tenant_a, [("inbound", text)]))


def test_own_earlier_reply_with_bo_con_sets_the_pairing(tenant_a):
    conv = _chat(
        tenant_a,
        [
            ("inbound", "Alo"),
            ("outbound", "Dạ bố, con nghe đây ạ"),
            ("inbound", "Học viện AI có mấy cơ sở?"),
        ],
    )
    assert "earlier replies" in family_pairing(conv)


def test_saved_family_name_is_family(tenant_a):
    conv = _chat(tenant_a, [("inbound", "Học viện AI ở đâu?")], name="Con gái yêu")
    assert "family title" in family_pairing(conv)


@pytest.mark.parametrize(
    "messages",
    [
        [("inbound", "Cho mình hỏi khoá AI bao nhiêu tiền?")],
        [("inbound", "Nhà tôi nuôi 3 con mèo, có mấy con?")],
        [
            ("inbound", "Khoá học cho cả gia đình được không?"),
            ("outbound", "Dạ bố mẹ và con cùng học được ạ"),
        ],
    ],
)
def test_customers_are_not_taken_for_family(tenant_a, messages):
    assert family_pairing(_chat(tenant_a, messages, name="Khách Hà")) == ""


def test_family_on_consultant_channel_gets_no_consulting(tenant_a):
    conv = _chat(tenant_a, INCIDENT, config=CONSULTANT)
    assert contact_group(conv).startswith("N (family)")
    assert sales_stage(conv) == ""
    volatile = build_volatile_prompt(conv, MemoryContext(recent=list(conv.messages.all())))
    assert "Family: this contact is family" in volatile
    assert "First contact" not in volatile


@pytest.mark.parametrize("speak_as", ["owner", "assistant", "consultant"])
def test_hold_rule_reaches_every_channel(tenant_a, speak_as):
    AIControl.objects.update_or_create(tenant=tenant_a, defaults={"speak_as": speak_as})
    prompt = build_stable_prompt(tenant_a)
    assert "Bổ sung V5.4, the pairing holds for the whole chat" in prompt
    assert "A knowledge or business question from family is still family" in prompt


def test_brain_version_is_v54_or_later(tenant_a):
    assert brain.version_at_least("V5.4")
    assert f"bộ não Zalo AI {brain.BRAIN_VERSION}" in build_stable_prompt(tenant_a)
