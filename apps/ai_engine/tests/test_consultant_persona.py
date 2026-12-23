"""07/12/2026: a second Zalo account added to consult customers is "AI - Trợ lý Thầy Sơn".

It introduces itself by that name, says "em"/"anh/chị" to new contacts (V5.8), then picks
Em/Anh/Cháu/Tôi by context. Set per channel, so the owner's own account keeps answering as
the owner in the same tenant.
"""

import pytest

from apps.ai_engine.models import AIControl, OwnerProfile
from apps.ai_engine.prompt import (
    _owner_title,
    build_prompt,
    build_stable_prompt,
    build_volatile_prompt,
    channel_persona,
)
from apps.memory.services import MemoryContext
from common.models import AuditLog
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory

pytestmark = pytest.mark.django_db

NAME = "AI - Trợ lý Thầy Sơn"


@pytest.fixture
def consult_channel(tenant_a):
    return ChannelFactory(
        tenant=tenant_a,
        channel_type="zalo_personal",
        config={"speak_as": "consultant", "assistant_name": NAME, "limits": {"x": 1}},
    )


def test_owner_title_from_assistant_name():
    assert _owner_title(NAME, "Sơn") == "Thầy Sơn"
    assert _owner_title("Trợ lý thầy Sơn", "Sơn") == "thầy Sơn"
    assert _owner_title("Trợ lý AI của Cô Ưng Quyên", "Quyên") == "Quyên"
    assert _owner_title("Bot", "Sơn") == "Sơn"


def test_channel_override_only_changes_that_channel(tenant_a, consult_channel):
    OwnerProfile.objects.create(tenant=tenant_a, owner_name="Nguyễn Thế Sơn")
    main = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal")
    consultant = build_stable_prompt(tenant_a, consult_channel)
    owner = build_stable_prompt(tenant_a, main)
    assert f"You are {NAME}, Thầy Sơn's AI assistant on Zalo" in consultant
    assert f"Dạ em là {NAME}, rất vui được trò chuyện cùng anh/chị" in consultant
    assert f"Tôi là {NAME}" not in consultant
    assert "Saying 'AI' is fine here because it is part of your name" in consultant
    assert "You are on duty 24/7, weekends and public holidays included" in consultant
    assert "on duty 24/7" not in owner
    # The owner's own account keeps the old behaviour (AI writes as the owner).
    assert "as if the owner typed them" in owner
    assert NAME not in owner
    assert build_stable_prompt(tenant_a) == owner


def test_tenant_wide_consultant_setting(tenant_a):
    AIControl.objects.update_or_create(
        tenant=tenant_a, defaults={"speak_as": "consultant", "assistant_name": NAME}
    )
    prompt = build_stable_prompt(tenant_a)
    assert f"Em là {NAME}" in prompt and f"Cháu là {NAME}" in prompt


def test_bad_override_is_ignored(tenant_a):
    channel = ChannelFactory(tenant=tenant_a, config={"speak_as": "boss", "assistant_name": " "})
    assert channel_persona(channel) == {}
    assert channel_persona(None) == {}


def test_first_contact_hint_until_something_was_sent(consult_channel):
    contact = ContactFactory(channel=consult_channel, display_name="Khách mới")
    conv = ConversationFactory(contact=contact, channel=consult_channel)
    MessageFactory(conversation=conv, content="Chào bạn")
    volatile = build_volatile_prompt(conv, MemoryContext())
    assert "First contact: nothing has been sent to this contact yet" in volatile
    MessageFactory(conversation=conv, content="Tôi là ...", direction="outbound")
    assert "First contact" not in build_volatile_prompt(conv, MemoryContext())
    assert NAME in build_prompt(conv, MemoryContext()).stable


def test_owner_channel_has_no_first_contact_hint(tenant_a):
    main = ChannelFactory(tenant=tenant_a)
    conv = ConversationFactory(contact=ContactFactory(channel=main), channel=main)
    assert "First contact" not in build_volatile_prompt(conv, MemoryContext())


def test_persona_api_merges_config_and_audits(client_a, consult_channel):
    url = f"/api/channels/{consult_channel.id}/persona/"
    body = client_a.get(url).json()
    assert body["speak_as"] == "consultant" and body["assistant_name"] == NAME
    assert body["identity"]["role_label"] == "Nick trợ lý (khách)"
    r = client_a.patch(url, {"assistant_name": "AI - Trợ lý Cô Lan"}, format="json")
    assert r.status_code == 200, r.content
    consult_channel.refresh_from_db()
    assert consult_channel.config["assistant_name"] == "AI - Trợ lý Cô Lan"
    assert consult_channel.config["limits"] == {"x": 1}  # other keys kept
    r = client_a.patch(url, {"speak_as": "", "assistant_name": ""}, format="json")
    consult_channel.refresh_from_db()
    assert "speak_as" not in consult_channel.config
    assert "assistant_name" not in consult_channel.config
    assert AuditLog.objects.filter(action="channel.persona_changed").count() == 2
    bad = client_a.patch(url, {"speak_as": "boss"}, format="json")
    assert bad.status_code == 400


def test_persona_api_is_tenant_scoped(client_b, consult_channel):
    assert client_b.get(f"/api/channels/{consult_channel.id}/persona/").status_code == 404


def test_mother_child_history_beats_first_contact_rule(consult_channel):
    """07/12/2026: a mother wrote "Con gái iu ơi ... trường mẹ" and got "Tôi ... bác"."""
    contact = ContactFactory(channel=consult_channel, display_name="Ưng Thu Quyên")
    conv = ConversationFactory(contact=contact, channel=consult_channel)
    MessageFactory(
        conversation=conv,
        content="Con gái iu ơi, trường mẹ đang muốn đào tạo AI cho 100 giáo viên",
    )
    MessageFactory(conversation=conv, content="Gọi sớm cho khách nhé")
    volatile = build_volatile_prompt(conv, MemoryContext())
    assert "Family: this contact is family of this Zalo account's owner" in volatile
    assert "'mẹ' and 'con'" in volatile
    assert "First contact" not in volatile
    stable = build_prompt(conv, MemoryContext()).stable
    assert f"Dạ con là {NAME}" in stable
    assert "This beats the new-contact 'em'/'anh/chị' rule" in stable


@pytest.mark.parametrize(
    "text",
    ["Chào bạn, mình cần tư vấn", "Con mèo nhà tôi", "Mẹ tôi muốn học AI"],
)
def test_no_family_hint_without_parent_child_pairing(consult_channel, text):
    contact = ContactFactory(channel=consult_channel, display_name="Khách")
    conv = ConversationFactory(contact=contact, channel=consult_channel)
    MessageFactory(conversation=conv, content=text)
    volatile = build_volatile_prompt(conv, MemoryContext())
    assert "Family:" not in volatile
    assert "First contact" in volatile


def test_family_relationship_alone_gives_family_hint(consult_channel):
    contact = ContactFactory(channel=consult_channel, display_name="Mẹ", relationship_type="family")
    conv = ConversationFactory(contact=contact, channel=consult_channel)
    MessageFactory(conversation=conv, content="Alo")
    assert "Family: this contact is family" in build_volatile_prompt(conv, MemoryContext())
