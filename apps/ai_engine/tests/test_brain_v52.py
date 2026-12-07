"""Bổ sung V5.2 (07/12/2026): fixes from the 40-case run on the real model."""

import pytest

from apps.ai_engine.models import AIControl
from apps.ai_engine.prompt import build_stable_prompt, family_pronouns
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory

pytestmark = pytest.mark.django_db

CONSULTANT = {"speak_as": "consultant", "assistant_name": "AI - Trợ lý Thầy Sơn"}


@pytest.mark.parametrize("speak_as", ["owner", "assistant", "consultant"])
def test_agreed_plan_and_hold_word_rules_reach_every_channel(tenant_a, speak_as):
    AIControl.objects.update_or_create(tenant=tenant_a, defaults={"speak_as": speak_as})
    prompt = build_stable_prompt(tenant_a)
    assert "a plan already agreed in this chat is not a new invitation" in prompt
    assert "not 'chưa có thông tin chắc chắn'" in prompt


def _mother_chat(tenant, config, replied=False):
    channel = ChannelFactory(tenant=tenant, channel_type="zalo_personal", config=config)
    conv = ConversationFactory(contact=ContactFactory(channel=channel))
    MessageFactory(conversation=conv, content="Mẹ gửi con số chú Ba nhé")
    if replied:
        MessageFactory(conversation=conv, direction="outbound", content="Dạ con nhận rồi ạ")
    MessageFactory(conversation=conv, content="Con nhận được chưa con?")
    return conv


def test_family_on_assistant_account_first_reply_says_who_answers(tenant_a):
    hint = family_pronouns(_mother_chat(tenant_a, CONSULTANT))
    assert "'Dạ con là AI - Trợ lý Thầy Sơn" in hint


def test_family_intro_only_before_anything_was_sent(tenant_a):
    hint = family_pronouns(_mother_chat(tenant_a, CONSULTANT, replied=True))
    assert hint and "Nothing has been sent to them yet" not in hint


def test_owner_account_family_hint_has_no_assistant_intro(tenant_a):
    hint = family_pronouns(_mother_chat(tenant_a, {}))
    assert hint and "Dạ con là" not in hint


def test_consultant_stable_rule_mentions_family_intro(tenant_a):
    channel = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal", config=CONSULTANT)
    assert "Family still learn who is answering" in build_stable_prompt(tenant_a, channel)
