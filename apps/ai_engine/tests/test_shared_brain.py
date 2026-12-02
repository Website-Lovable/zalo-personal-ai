"""The Zalo AI brain is shared by every account; Settings › Trợ lý AI only adds the owner's own
profile and style (02/12/2026)."""

import pytest

from apps.ai_engine.models import CommunicationStyle, OwnerProfile
from apps.ai_engine.prompt import build_stable_prompt, build_volatile_prompt
from apps.ai_engine.tests.test_brain_doc import _phrases
from apps.memory.services import MemoryContext

pytestmark = pytest.mark.django_db


def _rules(prompt: str, owner: str) -> str:
    # Only the owner's name may differ (e.g. "Trợ lý của Sơn").
    rules = prompt.split("## Rules", 1)[1].split("## Output", 1)[0]
    return rules.replace(owner, "<owner>")


def test_every_account_gets_the_same_brain(tenant_a, tenant_b):
    # tenant_a has filled in Settings › Trợ lý AI, tenant_b is a brand-new account.
    OwnerProfile.objects.create(
        tenant=tenant_a,
        owner_name="Sơn",
        occupation="Giám đốc kinh doanh",
        custom_knowledge="Gói tư vấn từ 5 triệu.",
    )
    CommunicationStyle.objects.create(tenant=tenant_a, formality_level=3, emoji_usage="often")
    a, b = build_stable_prompt(tenant_a), build_stable_prompt(tenant_b)
    assert _rules(a, "Sơn") == _rules(b, tenant_b.name)
    assert "shared Zalo AI brain and apply to every account the same way" in b
    owner_phrases = [p for p in _phrases() if p in a]
    assert len(owner_phrases) >= 20
    assert [p for p in owner_phrases if p not in b] == []


def test_owner_settings_cannot_switch_off_safety(tenant_a):
    prompt = build_stable_prompt(tenant_a)
    assert "never switch off the safety rules" in prompt
    assert "let them win over the generic defaults" in prompt


def test_every_settings_field_reaches_the_prompt(tenant_a):
    OwnerProfile.objects.create(
        tenant=tenant_a,
        owner_name="Sơn",
        owner_gender="male",
        occupation="Giám đốc kinh doanh",
        expertise_areas=["Đào tạo AI"],
        education="Thạc sĩ QTKD",
        personality_traits=["Vui vẻ", "Thẳng thắn"],
        values_and_beliefs="Giữ chữ tín",
        custom_knowledge="Gói tư vấn từ 5 triệu.",
        topics_to_avoid=["chính trị"],
    )
    CommunicationStyle.objects.create(
        tenant=tenant_a,
        formality_level=3,
        emoji_usage="often",
        typical_greeting="Chào em",
        typical_farewell="Thương em",
        sample_messages=["Anh nhận rồi nhé"],
        language_patterns={"phrases": ["ok em", "nhé"]},
    )
    prompt = build_stable_prompt(tenant_a)
    for text in (
        "Name: Sơn",
        "Gender: male",
        "Nghề nghiệp: Giám đốc kinh doanh",
        "Chuyên môn: Đào tạo AI",
        "Học vấn: Thạc sĩ QTKD",
        "Tính cách: Vui vẻ, Thẳng thắn",
        "Quan điểm, giá trị: Giữ chữ tín",
        "Gói tư vấn từ 5 triệu.",
        "Topics to avoid (hand over to the owner): chính trị",
        "Mức trang trọng: 3/10",
        "Hay dùng emoji.",
        "Câu chào quen dùng: Chào em",
        "Câu kết quen dùng: Thương em",
        "Từ ngữ, cách nói hay dùng: ok em, nhé",
        "- Anh nhận rồi nhé",
    ):
        assert text in prompt, text


def test_pet_phrases_keep_older_keys(tenant_a):
    CommunicationStyle.objects.create(
        tenant=tenant_a, language_patterns={"phrases": ["nhé"], "xung_ho": "anh"}
    )
    assert 'Từ ngữ, cách nói hay dùng: nhé; {"xung_ho": "anh"}' in build_stable_prompt(tenant_a)
    CommunicationStyle.objects.filter(tenant=tenant_a).update(language_patterns={"x": 1})
    assert 'Từ ngữ, cách nói hay dùng: {"x": 1}' in build_stable_prompt(tenant_a)


def test_tone_per_relationship_reaches_the_contact_prompt(conversation):
    CommunicationStyle.objects.create(
        tenant=conversation.tenant,
        tone_by_relationship={conversation.contact.relationship_type: "ấm áp, hay đùa"},
    )
    text = build_volatile_prompt(conversation, MemoryContext(recent=[]))
    assert "Tone for this relationship: ấm áp, hay đùa" in text


def test_settings_api_saves_the_new_fields(client_a, tenant_a):
    response = client_a.patch(
        "/api/ai/profile/",
        {"education": "MBA", "personality_traits": ["Vui vẻ"], "values_and_beliefs": "Chữ tín"},
        format="json",
    )
    assert response.status_code == 200
    response = client_a.patch(
        "/api/ai/style/",
        {
            "language_patterns": {"phrases": ["ok em"]},
            "tone_by_relationship": {"customer": "lịch sự"},
        },
        format="json",
    )
    assert response.status_code == 200
    prompt = build_stable_prompt(tenant_a)
    assert "Tính cách: Vui vẻ" in prompt and "cách nói hay dùng: ok em" in prompt
