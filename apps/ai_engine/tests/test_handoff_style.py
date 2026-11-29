"""Handoff style: everyday chat is answered naturally; only real handoff cases wait for a
person. The "strict" style keeps the previous behaviour as a switch back."""

import pytest

from apps.ai_engine import pipeline
from apps.ai_engine.models import AIControl, AIReplyLog
from apps.ai_engine.prompt import REPLY_SCHEMA, build_stable_prompt

pytestmark = pytest.mark.django_db
Outcome = AIReplyLog.Outcome


def test_new_tenants_default_to_natural(tenant_a):
    assert AIControl.for_tenant(tenant_a).handoff_style == "natural"


def test_natural_prompt_treats_affectionate_chat_as_normal(tenant_a):
    text = build_stable_prompt(tenant_a)
    assert "feelings (missing someone" in text
    assert "Set needs_human=true (the owner reviews your draft) only for" in text
    assert "End every reply with one open question" in text
    assert "when the reply needs the owner's decision" not in text


def test_strict_prompt_keeps_the_previous_rule(tenant_a):
    AIControl.objects.create(tenant=tenant_a, handoff_style="strict")
    text = build_stable_prompt(tenant_a)
    assert "when the reply needs the owner's decision" in text
    assert "feelings (missing someone" not in text


def test_schema_asks_for_a_handoff_reason():
    assert "handoff_reason" in REPLY_SCHEMA["required"]
    assert "none" in REPLY_SCHEMA["properties"]["handoff_reason"]["enum"]


def test_normal_chat_is_sent_automatically(llm, inbound):
    llm.reply("Anh cũng nhớ em, tối anh gọi nhé", needs_human=False, handoff_reason="none")
    run = pipeline.process_inbound_message(inbound("E nhớ anh lắm").pk)
    assert run.outcome == Outcome.SENT
    assert not any(r.startswith("handoff:") for r in run.reasons)


def test_real_handoff_still_waits_and_shows_the_reason(llm, inbound):
    llm.reply("Để anh xem rồi báo em", needs_human=True, handoff_reason="payment_or_legal")
    run = pipeline.process_inbound_message(inbound("Cho em vay 5 triệu").pk)
    assert run.outcome == Outcome.ESCALATED
    assert {"model_needs_human", "handoff:payment_or_legal"} <= set(run.reasons)


def test_owner_can_switch_style_via_api(client_a, tenant_a):
    response = client_a.patch("/api/ai/control/", {"handoff_style": "strict"}, format="json")
    assert response.status_code == 200, response.content
    assert response.json()["handoff_style"] == "strict"
    assert AIControl.for_tenant(tenant_a).handoff_style == "strict"
    bad = client_a.patch("/api/ai/control/", {"handoff_style": "loose"}, format="json")
    assert bad.status_code == 400


def test_invitation_prompt_is_not_a_commitment(tenant_a):
    text = build_stable_prompt(tenant_a)
    assert "This is NOT a commitment and NOT a reason to hand over" in text
    assert "Never state facts the profile, memory or this conversation do not give" in text
    assert "Tối nay mình đi xem phim đi anh" in text


@pytest.mark.parametrize("relationship", ["family", "friend", "unknown"])
def test_business_handoff_is_ignored_outside_business_contacts(
    llm, inbound, conversation, relationship
):
    conversation.contact.relationship_type = relationship
    conversation.contact.save()
    llm.reply("Để anh xem rồi báo em nhé", needs_human=True, handoff_reason="business_commitment")
    run = pipeline.process_inbound_message(inbound("Tối nay mình đi xem phim đi anh").pk)
    assert run.outcome == Outcome.SENT
    assert "ignored_handoff:business_commitment" in run.reasons


@pytest.mark.parametrize("relationship", ["customer", "partner"])
def test_business_handoff_still_waits_for_customers(llm, inbound, conversation, relationship):
    conversation.contact.relationship_type = relationship
    conversation.contact.save()
    llm.reply("Để anh xem rồi báo em nhé", needs_human=True, handoff_reason="business_commitment")
    run = pipeline.process_inbound_message(inbound("Bao giờ giao hàng cho em?").pk)
    assert run.outcome == Outcome.ESCALATED


def test_personal_handoff_reasons_are_kept_for_family(llm, inbound, conversation):
    conversation.contact.relationship_type = "family"
    conversation.contact.save()
    llm.reply("Anh xin lỗi em", needs_human=True, handoff_reason="upset")
    run = pipeline.process_inbound_message(inbound("Anh chẳng quan tâm em gì cả").pk)
    assert run.outcome == Outcome.ESCALATED


def test_strict_style_never_ignores_a_handoff(llm, inbound, conversation):
    AIControl.objects.create(tenant=conversation.tenant, handoff_style="strict")
    conversation.contact.relationship_type = "family"
    conversation.contact.save()
    llm.reply("Để anh xem", needs_human=True, handoff_reason="business_commitment")
    run = pipeline.process_inbound_message(inbound("Tối nay đi xem phim nhé").pk)
    assert run.outcome == Outcome.ESCALATED


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Anh Thanh 805 B3", "'anh' and refers to himself as 'em'"),
        ("Chị Hoa", "'chị' and refers to himself as 'em'"),
        ("Chú Ba", "'chú' and refers to himself as 'cháu'"),
        ("Vo Yeu", ""),
        ("Anh", ""),
        ("", ""),
    ],
)
def test_pronoun_hint_from_saved_name(name, expected):
    from apps.ai_engine.prompt import pronoun_hint

    hint = pronoun_hint(name)
    assert (expected in hint) if expected else hint == ""


def test_pronoun_hint_reaches_the_prompt(conversation):
    from apps.ai_engine.prompt import build_volatile_prompt
    from apps.memory.services import MemoryContext

    conversation.contact.display_name = "Anh Thanh 805 B3"
    conversation.contact.save()
    text = build_volatile_prompt(conversation, MemoryContext(recent=[]))
    assert "Pronouns: the owner saved this contact as 'Anh Thanh 805 B3'" in text
    assert "keep exactly the pairing the owner already used" in build_stable_prompt(
        conversation.tenant
    )


def test_prompt_mirrors_the_contacts_pronouns_without_history(tenant_a):
    text = build_stable_prompt(tenant_a)
    assert "take pronouns from the contact's own words" in text
    assert "Never mix pairings in one reply" in text


def test_owner_name_from_profile_wins_over_tenant_name(tenant_a, client_a):
    from apps.ai_engine.models import OwnerProfile

    tenant_a.name = "Trợ lý Zalo AI của Son Nguyen"
    tenant_a.save()
    assert "You are Sơn's" not in build_stable_prompt(tenant_a)
    response = client_a.patch("/api/ai/profile/", {"owner_name": "Sơn"}, format="json")
    assert response.status_code == 200, response.content
    assert OwnerProfile.objects.get(tenant=tenant_a).owner_name == "Sơn"
    assert "You are Sơn's personal assistant" in build_stable_prompt(tenant_a)


def test_owner_name_falls_back_to_the_zalo_account_name(tenant_a):
    from tests.factories import ChannelFactory

    tenant_a.name = "Trợ lý Zalo AI của Son Nguyen"
    tenant_a.save()
    ChannelFactory(tenant=tenant_a, config={"zalo_display_name": "Nguyễn Thế Sơn"})
    text = build_stable_prompt(tenant_a)
    assert "You are Nguyễn Thế Sơn's personal assistant" in text
    assert "their assistant (Trợ lý Zalo AI của Son Nguyen)" in text
