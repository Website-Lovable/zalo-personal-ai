"""Family members are recognised from how they talk, harmless requests (a poem) are done, and
the AI can speak openly as the owner's assistant.

Regression for 30/11/2026: Cô Quyên's daughter asked "mẹ làm 1 bài thơ ... tặng con gái" and
the AI answered "Mình không phải mẹ của con nên không làm thơ tặng con ... được đâu".
"""

import pytest

from apps.ai_engine.models import AIControl, OwnerProfile
from apps.ai_engine.prompt import build_stable_prompt

pytestmark = pytest.mark.django_db


def test_prompt_recognises_children_and_never_denies_them(tenant_a):
    text = build_stable_prompt(tenant_a)
    assert "calls the owner 'mẹ'" in text
    assert "own child, even when the relationship below is unknown" in text
    assert "Never tell a contact they have the wrong person" in text
    assert "'Mình không phải mẹ của con' is wrong" in text


def test_prompt_fulfils_poems_in_the_requested_form(tenant_a):
    text = build_stable_prompt(tenant_a)
    assert "write the poem" in text
    assert "thất ngôn bát cú Đường luật = 8 lines of 7 syllables" in text
    assert "lục bát" in text
    assert "several requests that were not answered yet" in text
    assert "summary can contain mistakes" in text


def test_strict_style_keeps_the_family_rules(tenant_a):
    AIControl.objects.create(tenant=tenant_a, handoff_style="strict")
    assert "Never tell a contact they have the wrong person" in build_stable_prompt(tenant_a)


def test_owner_gender_drives_kinship_words(tenant_a):
    assert "infer it from how contacts address the owner" in build_stable_prompt(tenant_a)
    OwnerProfile.objects.create(tenant=tenant_a, owner_name="Ưng Thu Quyên", owner_gender="female")
    text = build_stable_prompt(tenant_a)
    assert "Name: Ưng Thu Quyên" in text
    assert "Gender: female. Her children call her 'mẹ'" in text
    assert "'mẹ/má' for a mother" in text
    OwnerProfile.objects.filter(tenant=tenant_a).update(owner_gender="male")
    assert "His children call him 'bố'" in build_stable_prompt(tenant_a)


def test_default_speaks_as_the_owner(tenant_a):
    text = build_stable_prompt(tenant_a)
    assert "as if the owner typed them" in text
    assert "trợ lý làm thơ tặng con" not in text


def test_assistant_role_speaks_as_named_assistant(tenant_a):
    OwnerProfile.objects.create(tenant=tenant_a, owner_name="Ưng Thu Quyên", owner_gender="female")
    AIControl.objects.create(
        tenant=tenant_a, speak_as="assistant", assistant_name="Trợ lý AI của Cô Ưng Quyên"
    )
    text = build_stable_prompt(tenant_a)
    assert text.startswith("You are Trợ lý AI của Cô Ưng Quyên, Ưng Thu Quyên's personal")
    assert "You speak as 'Trợ lý AI của Cô Ưng Quyên', the owner's assistant" in text
    assert "trợ lý làm thơ tặng con thay mẹ" in text
    assert "as if the owner typed them" not in text
    # The bot question names the assistant, not the tenant (was "Công ty test 1").
    assert "asked their assistant (Trợ lý AI của Cô Ưng Quyên)" in text
    assert tenant_a.name not in text.split("## Rules")[1]


def test_assistant_name_falls_back_to_owner(tenant_a):
    OwnerProfile.objects.create(tenant=tenant_a, owner_name="Quyên")
    AIControl.objects.create(tenant=tenant_a, speak_as="assistant")
    assert "You are Trợ lý của Quyên, Quyên's" in build_stable_prompt(tenant_a)


def test_bot_question_answered_truthfully_on_first_ask(tenant_a):
    """V4.5 (bộ não mục 2): no more waiting for a second ask before admitting it's an AI."""
    text = build_stable_prompt(tenant_a)
    assert "If asked whether they are talking to a bot" in text
    assert "do not wait for a second ask like before" in text
    assert "If they insist a second time" not in text


def test_v45_human_touch_rules_are_in_the_prompt(tenant_a):
    text = build_stable_prompt(tenant_a)
    assert "catch and gently correct yourself mid-reply" in text
    assert "Controlled imperfection: in greetings, filler words" in text
    assert "Keep English loanwords the contact already used" in text
    assert "three messages in a row fully in English" in text
    assert "you cannot listen to them yet" in text
    assert "confirm you received it; do not open or read its content" in text
    assert "never open it or tell the contact to click it" in text


def test_settings_api_saves_role_and_gender(client_a, tenant_a):
    r = client_a.patch(
        "/api/ai/control/",
        {"speak_as": "assistant", "assistant_name": "Trợ lý AI của Cô Ưng Quyên"},
        format="json",
    )
    assert r.status_code == 200, r.content
    control = AIControl.objects.get(tenant=tenant_a)
    assert control.speak_as == "assistant"
    assert control.assistant_name == "Trợ lý AI của Cô Ưng Quyên"
    r = client_a.patch("/api/ai/profile/", {"owner_gender": "female"}, format="json")
    assert r.status_code == 200, r.content
    assert OwnerProfile.objects.get(tenant=tenant_a).owner_gender == "female"
    assert client_a.patch("/api/ai/control/", {"speak_as": "x"}, format="json").status_code == 400
