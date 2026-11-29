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
