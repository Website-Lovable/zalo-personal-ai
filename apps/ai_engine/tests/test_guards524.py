"""Bổ sung V5.24-4..8: the rules checked in code after the first real-model run (24/12/2026)."""

from types import SimpleNamespace

import pytest

from apps.ai_engine import guards524
from apps.ai_engine.models import AIControl
from apps.ai_engine.pipeline import generate_draft
from apps.ai_engine.prompt import build_volatile_prompt
from apps.memory.services import MemoryContext
from apps.permissions import checker
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory

INVITE = "Anh tiện để lại tên và số điện thoại để chuyên viên gọi nhé ạ?"


def chat(*texts):
    """ ">text" is the account's, anything else the contact's. Returns (recent, pending)."""
    recent = [
        SimpleNamespace(
            content=t.lstrip(">"), direction="outbound" if t.startswith(">") else "inbound"
        )
        for t in texts
    ]
    pending = []
    for message in reversed(recent):
        if message.direction != "inbound":
            break
        pending.insert(0, message)
    return recent, pending


def polish(reply, *texts, group="customer", relationship="customer", respectful=False):
    recent, pending = chat(*texts)
    return guards524.polish(
        reply, recent, pending, group=group, relationship=relationship, respectful=respectful
    )


def hints(*texts, **kwargs):
    recent, pending = chat(*texts)
    kwargs.setdefault("group", "customer")
    return "\n".join(guards524.hints(recent, pending, **kwargs))


def test_a_second_invite_is_taken_out():
    reply = f"Dạ em mừng vì anh thấy hướng này hợp. {INVITE} Số chỉ dùng cho việc tư vấn này ạ."
    text, reasons = polish(reply, "hỏi", f">{INVITE}", "ừ hay đấy")
    assert text == "Dạ em mừng vì anh thấy hướng này hợp."
    assert reasons == ["repeat_invite_removed"]


@pytest.mark.parametrize(
    "texts",
    [
        ("anh quan tâm",),  # the first invite
        (f">{INVITE}", "em gọi cho anh đi"),  # the contact brings it up again
    ],
)
def test_an_invite_that_is_due_stays(texts):
    reply = f"Dạ em ghi nhận ạ. {INVITE}"
    assert polish(reply, *texts) == (reply, [])


def test_a_third_question_in_a_row_is_taken_out():
    history = ("a", ">Anh bán gì ạ?", "b", ">Mỗi ngày bao nhiêu đơn ạ?", "c")
    text, reasons = polish(
        "Hai bạn trực thì nên có mẫu chung. Anh muốn em gợi ý không ạ?", *history
    )
    assert text == "Hai bạn trực thì nên có mẫu chung."
    assert reasons == ["question_removed"]
    # A reply that is only a question has nothing else to say: left as it is.
    assert polish("Anh đang bán trên sàn nào ạ?", *history)[0] == "Anh đang bán trên sàn nào ạ?"
    # Two in a row are allowed.
    two = "Hai bạn trực thì nên có mẫu chung. Anh bán gì ạ?"
    assert polish(two, "a", ">Anh bán gì ạ?", "b")[0] == two


def test_bare_answers_stop_the_suggesting():
    history = (">Anh gom từ đâu ạ?", "ok", ">Vậy mình để đó nhé.", "ừ")
    text, _ = polish("Em đoán sửa file mới lâu. Anh có mấy người làm ạ?", *history)
    assert text == "Em đoán sửa file mới lâu."
    assert "thôi gợi" in hints(*history)


def test_the_third_da_in_a_row_is_dropped():
    history = ("a", ">Dạ em chào anh.", "b", ">Dạ được anh.", "c")
    assert polish("Dạ, mất khách vì chậm thì tiếc thật.", *history) == (
        "Mất khách vì chậm thì tiếc thật.",
        ["da_removed"],
    )
    assert polish("Dạ cháu nghe cô ạ.", *history, respectful=True)[1] == []
    assert polish("Dạ được anh.", "a", ">Em chào anh.", "b")[1] == []


def test_a_friend_is_never_opened_with_da():
    text, _ = polish("Dạ để tôi xem nhé ông.", "nhậu không", group="family", relationship="friend")
    assert text == "Để tôi xem nhé ông."
    assert "bạn của chủ" in hints("nhậu không", group="family", relationship="friend")


@pytest.mark.parametrize(
    ("texts", "kwargs", "expected"),
    [
        (("Anh quản lý kho, giao ca hay sót",), {}, "cho một mẹo"),
        (("Anh nuôi yến, muốn dùng AI",), {}, "chưa rành"),
        (("e viết hộ c tin nhắc khách nợ tiền",), {}, "viết ngay"),
        (("Mày làm ăn chán thế",), {}, "handoff_reason 'upset'"),
        (("Chào em",), {"returning": True}, "Khách quay lại"),
        (
            ("Đọc giúp mã vừa nhận",),
            {"group": "family", "relationship": "family", "name": "Mẹ"},
            "xưng 'con', gọi 'mẹ'",
        ),
        (("Bố ơi",), {"group": "family", "as_owner": True}, "không tự hứa thay chủ"),
        ((f">{INVITE}", "ừ"), {}, "đã mời"),
    ],
)
def test_hint_for_the_turn(texts, kwargs, expected):
    assert expected in hints(*texts, **kwargs)


@pytest.mark.parametrize("text", ["Chào em", "chị làm lông mày", "Anh nuôi con nhỏ"])
def test_plain_messages_get_no_hint(text):
    assert hints(text) == ""


def test_owner_voice_promises_and_bot_questions_wait_for_the_owner():
    _, pending = chat("Con báo bà nội nhập viện")
    promise = "Bố đang nghĩ cách thu xếp để về với mẹ con mình ngay."
    assert guards524.needs_owner(promise, pending, as_owner=True, disclose=True) == [
        "owner_promise"
    ]
    assert guards524.needs_owner(promise, pending, as_owner=False, disclose=True) == []
    assert (
        guards524.needs_owner("Để bố xem rồi báo con.", pending, as_owner=True, disclose=True) == []
    )
    _, asked = chat("Em là người hay máy?")
    assert guards524.needs_owner("Sao thế?", asked, as_owner=True, disclose=False) == [
        "asks_if_bot"
    ]
    assert guards524.needs_owner("Em là trợ lý AI ạ.", asked, as_owner=True, disclose=True) == []


@pytest.mark.parametrize("as_owner", [True, False])
def test_may_tao_never_goes_out_by_itself(as_owner):
    _, pending = chat("Bà nội tôi mất rồi")
    reply = "Tao buồn quá, mày giữ sức nhé."
    held = guards524.needs_owner(reply, pending, as_owner=as_owner, disclose=True)
    assert held == ["rude_pronoun"]
    brows = "Chị làm lông mày xong nhớ kiêng nước."
    assert guards524.needs_owner(brows, pending, as_owner=as_owner, disclose=True) == []


@pytest.fixture
def conversation(settings, tenant_a):
    settings.AI_BRAIN_V524_TENANT_IDS = {tenant_a.pk}
    channel = ChannelFactory(
        tenant=tenant_a, channel_type="zalo_personal", config={"speak_as": "consultant"}
    )
    contact = ContactFactory(channel=channel, relationship_type="customer")
    return ConversationFactory(contact=contact, channel=channel)


def say(conversation, *texts):
    for text in texts:
        direction = "outbound" if text.startswith(">") else "inbound"
        MessageFactory(conversation=conversation, content=text.lstrip(">"), direction=direction)


@pytest.mark.django_db
def test_pipeline_applies_the_guards(llm, conversation):
    say(conversation, "Anh cần tư vấn", f">Dạ {INVITE}", "Anh quản lý kho, giao ca hay sót")
    llm.reply(f"Phiếu giao ca ghi ba ý là đỡ sót. {INVITE}")
    memory = MemoryContext(recent=list(conversation.messages.order_by("id")))
    volatile = build_volatile_prompt(conversation, memory)
    assert "Riêng cho tin này" in volatile and "cho một mẹo" in volatile
    decision = checker.Decision(action=checker.AUTO)
    draft = generate_draft(conversation, decision)
    assert draft.draft == "Phiếu giao ca ghi ba ý là đỡ sót."
    assert "repeat_invite_removed" in decision.reasons


@pytest.mark.django_db
def test_pipeline_holds_a_promise_made_as_the_owner(llm, conversation):
    conversation.channel.config = {"speak_as": "owner"}
    conversation.channel.save(update_fields=["config"])
    conversation.contact.relationship_type = "family"
    conversation.contact.save(update_fields=["relationship_type"])
    AIControl.for_tenant(conversation.tenant)
    say(conversation, "Bà nội vừa nhập viện bố ạ")
    llm.reply("Bố sẽ về ngay con nhé.")
    decision = checker.Decision(action=checker.AUTO)
    generate_draft(conversation, decision)
    assert decision.action != checker.AUTO
    assert "owner_promise" in decision.reasons
