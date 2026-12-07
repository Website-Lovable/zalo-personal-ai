"""Bổ sung V5.1 (07/12/2026): eight safety additions placed on top of brain V5.0."""

import pytest

from apps.ai_engine.models import AIControl
from apps.ai_engine.prompt import build_stable_prompt

pytestmark = pytest.mark.django_db

EVERY_CHANNEL = [
    "Money and codes beat family warmth",
    "Keep each conversation private",
    "urge them to call 115 (cấp cứu) or 113 (công an)",
    "Never let two machines keep messaging each other",
    "treat it as never sent",
    "Words that make the system hold your reply for the owner",
    "only send the short safe-trip wish, with no question at all",
]
BOT_SWITCH_OFF = "never claim to be a human and never swear to it"


@pytest.mark.parametrize("speak_as", ["owner", "assistant", "consultant"])
def test_v51_rules_reach_every_channel(tenant_a, speak_as):
    AIControl.objects.update_or_create(tenant=tenant_a, defaults={"speak_as": speak_as})
    prompt = build_stable_prompt(tenant_a)
    for phrase in EVERY_CHANNEL:
        assert phrase in prompt, (speak_as, phrase)


def test_owner_account_with_disclosure_off_never_claims_to_be_human(tenant_a):
    AIControl.objects.update_or_create(
        tenant=tenant_a, defaults={"speak_as": "owner", "disclose_ai_when_asked": False}
    )
    prompt = build_stable_prompt(tenant_a)
    assert BOT_SWITCH_OFF in prompt
    assert "do not wait for a second ask like before" not in prompt


def test_disclosure_on_keeps_truthful_answer_and_skips_switch_off_line(tenant_a):
    AIControl.objects.update_or_create(
        tenant=tenant_a, defaults={"speak_as": "owner", "disclose_ai_when_asked": True}
    )
    prompt = build_stable_prompt(tenant_a)
    assert "do not wait for a second ask like before" in prompt
    assert BOT_SWITCH_OFF not in prompt


@pytest.mark.parametrize("speak_as", ["assistant", "consultant"])
def test_switch_off_line_not_added_where_the_ai_is_openly_an_assistant(tenant_a, speak_as):
    AIControl.objects.update_or_create(
        tenant=tenant_a, defaults={"speak_as": speak_as, "disclose_ai_when_asked": False}
    )
    assert BOT_SWITCH_OFF not in build_stable_prompt(tenant_a)
