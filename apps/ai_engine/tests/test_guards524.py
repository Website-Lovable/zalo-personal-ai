"""Bổ sung V5.24-4..8 and V5.25: the rules checked in code after the real-model runs."""

from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.ai_engine import guards524
from apps.ai_engine.models import AIControl
from apps.ai_engine.pipeline import generate_draft
from apps.ai_engine.prompt import build_volatile_prompt
from apps.integrations.crs.models import CRSLead
from apps.memory.services import MemoryContext
from apps.permissions import checker
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory

INVITE = "Anh tiện để lại tên và số điện thoại để chuyên viên gọi nhé ạ?"
NUMBER_USE = "Số của anh/chị chỉ dùng để tư vấn đúng việc này thôi ạ."
PHONE = "0912 345 678"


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


def polish(reply, *texts, group="customer", relationship="customer", **kwargs):
    recent, pending = chat(*texts)
    return guards524.polish(
        reply, recent, pending, group=group, relationship=relationship, **kwargs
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
    # The reply says "Anh", so the added sentence does too, not "anh/chị".
    added = NUMBER_USE.replace("anh/chị", "anh")
    assert polish(reply, *texts) == (f"{reply} {added}", ["number_use_added"])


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
        (("Anh quản lý kho, giao ca hay sót",), {}, "không bày các bước làm"),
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
        ((f">{INVITE}", "ừ"), {}, "chưa xin lại"),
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
    assert "Riêng cho tin này" in volatile and "không bày các bước làm" in volatile
    assert "Mẹo dùng được ngay" not in volatile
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


# ------------------------------------------------------------------ Bổ sung V5.25
REASSURED = "Anh cho em xin tên với số điện thoại nhé, số chỉ dùng cho việc này thôi ạ."
ASK = f">{REASSURED}"


@pytest.mark.parametrize(
    "texts",
    [
        ("anh quan tâm",),  # first time
        (ASK, "đội anh toàn làm tay", ">Sót đơn hay mất giờ hơn ạ?", "sót đơn"),  # second time
        (ASK, "gấp lắm em ơi"),  # ignored, but in a hurry now
    ],
)
def test_the_number_may_be_asked_twice(texts):
    reply = f"Việc này bên em có cách gỡ anh ạ. {REASSURED}"
    assert polish(reply, *texts) == (reply, [])


@pytest.mark.parametrize(
    "texts",
    [
        (ASK, "đội anh toàn làm tay"),  # ignored: not again in the very next message
        (ASK, "a", ">b.", "c", ASK, "d", ">e.", "f"),  # asked twice already
        (ASK, "thôi em", ">Vâng ạ.", "đội anh làm tay"),  # said no
        ("anh không cho số đâu",),  # said no before being asked
        (ASK, "thôi anh không để số đâu, sợ bị gọi suốt"),  # "gọi" in a refusal is not a wish
        (ASK, "để anh xem đã", ">Vâng ạ.", "đội anh làm tay"),
        (f"số anh {PHONE}", ">Dạ em nhận được rồi.", "gọi cho anh nhé"),  # already gave it
    ],
)
def test_the_number_is_not_asked_again(texts):
    reply = f"Việc này bên em có cách gỡ anh ạ. {REASSURED}"
    text, reasons = polish(reply, *texts)
    assert text == "Việc này bên em có cách gỡ anh ạ."
    assert "repeat_invite_removed" in reasons


@pytest.mark.parametrize(
    "texts",
    [
        (f"thế gọi cho a, {PHONE}, nhanh nhé",),
        (f"{PHONE}",),
        (f"Số anh {PHONE} nhé",),
    ],
)
def test_the_name_is_asked_when_only_the_number_came(texts):
    text, reasons = polish("Em nhận được rồi ạ.", *texts, you="anh")
    assert text == "Em nhận được rồi ạ. Anh cho em xin tên để bên em gọi cho đúng ạ."
    assert reasons == ["name_asked"]


@pytest.mark.parametrize(
    "texts",
    [
        (f"Minh, {PHONE}. gọi sau 3h nhé",),
        (f"Em cho người liên hệ chị Lan {PHONE} nhé",),
        ("anh là Tuấn", ">Dạ.", f"{PHONE}"),
        (">Anh cho em xin tên ạ.", "Tuấn", ">Dạ em ghi rồi.", f"{PHONE}"),
    ],
)
def test_a_name_already_given_is_not_asked_again(texts):
    assert polish("Em nhận được rồi ạ.", *texts) == ("Em nhận được rồi ạ.", [])


@pytest.mark.parametrize(
    "latest", ["Bên em làm ăn kiểu gì thế, nhắn từ hôm qua không ai trả lời", "gọi cho anh gấp"]
)
def test_someone_in_a_hurry_or_upset_is_asked_at_once(latest):
    text, reasons = polish("Dạ em xin lỗi ạ.", latest, you="anh")
    assert "Anh cho em xin tên với số điện thoại" in text
    assert reasons == ["urgent_invite_added"]
    assert "ngay trong tin này" in hints(latest)


def test_talk_about_calling_others_is_not_urgent():
    reply = "Khách không nghe máy thì mệt thật."
    assert polish(reply, "anh gọi cho khách mà không ai nghe, giá tăng gấp đôi")[0] == reply


def test_the_delete_offer_is_taken_out():
    reply = "Em ghi rồi ạ. Số của anh chỉ dùng cho việc này, anh muốn xóa thì cứ nhắn em ạ."
    text, reasons = polish(reply, "anh gửi nhé")
    assert text == "Em ghi rồi ạ. Số của anh chỉ dùng cho việc này ạ."
    assert reasons == ["delete_offer_removed"]
    alone = "Em ghi rồi ạ. Anh cần xóa thì nhắn em nhé."
    assert polish(alone, "anh gửi nhé")[0] == "Em ghi rồi ạ."
    asked = "Dạ anh muốn xóa thì em báo người phụ trách."
    assert polish(asked, "xóa số giúp anh")[0] == asked


def test_figures_already_said_are_not_repeated():
    lines = hints("A hỏi giá cho 20 người", ">Cho 20 người thì tùy nội dung ạ.", "2 phòng")
    assert "Đã nhắc 20 người" in lines


def test_a_child_is_not_answered_with_da():
    text, _ = polish(
        "Dạ con giỏi quá!", "Bố ơi con được 10 điểm", group="family", relationship="family"
    )
    assert text == "Con giỏi quá!"


def test_a_family_promise_waits_whatever_the_role():
    _, pending = chat("cuối tuần có về không")
    reply = "Mẹ nấu món gì thế, con về phụ mẹ nha."
    assert guards524.needs_owner(reply, pending, as_owner=False, disclose=True, family=True) == [
        "owner_promise"
    ]
    assert guards524.needs_owner(reply, pending, as_owner=False, disclose=True) == []


@pytest.mark.parametrize(
    "reply",
    [
        "Việc gom đơn đã chuyển chuyên viên bên em, anh cứ để sẵn danh sách.",
        "Em đã chuyển chuyên viên rồi ạ.",
        "Em chuyển rồi ạ, có ghi sẵn việc sót đơn.",
        "Em đã ghi nhu cầu gom báo cáo cho đội kinh doanh và chuyển chuyên viên.",
        "Dạ em đã báo Thầy Sơn ạ.",
    ],
)
def test_saying_it_was_passed_on_is_seen(reply):
    assert guards524.claims_handoff(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "Anh cho em xin tên với số thì em chuyển ngay ạ.",
        "Anh đã chuyển khoản chưa ạ?",
        'Chị gửi tin này: "Nếu anh đã chuyển rồi thì nhắn em một tiếng."',
        "Phần này em sẽ chuyển chuyên viên.",
    ],
)
def test_not_a_claim(reply):
    assert not guards524.claims_handoff(reply)


@pytest.mark.django_db
def test_pipeline_holds_a_handoff_that_did_not_happen(llm, conversation):
    say(conversation, "Anh làm tay suốt, sót đơn")
    llm.reply("Việc gom đơn đã chuyển chuyên viên bên em rồi ạ.")
    decision = checker.Decision(action=checker.AUTO)
    generate_draft(conversation, decision)
    assert decision.action != checker.AUTO
    assert "false_handoff_claim" in decision.reasons


@pytest.mark.django_db
def test_pipeline_lets_a_recorded_lead_be_confirmed(llm, conversation):
    CRSLead.objects.create(
        tenant=conversation.tenant,
        channel=conversation.channel,
        conversation=conversation,
        contact=conversation.contact,
        phone="0912345678",
        captured_at=timezone.now(),
    )
    say(conversation, "ok em")
    llm.reply("Em đã chuyển chuyên viên rồi ạ.")
    decision = checker.Decision(action=checker.AUTO)
    generate_draft(conversation, decision)
    assert "false_handoff_claim" not in decision.reasons


# ------------------------------------------------------- V5.25 after the real-model run


def test_a_made_up_track_record_is_cut_and_the_question_stays():
    reply = "Nhưng việc này bên em đã giúp nhiều nơi gỡ được, đội anh có mấy người ạ?"
    text, reasons = polish(reply, "em làm bao giờ chưa?")
    assert text == "Đội anh có mấy người ạ?"
    assert reasons == ["invented_claim_removed"]


def test_a_made_up_track_record_alone_waits_for_the_owner():
    recent, pending = chat("em làm bao giờ chưa?")
    reply = "Bên em gặp nhiều rồi ạ."
    assert guards524.needs_owner(reply, pending, as_owner=False, disclose=True) == [
        "invented_claim"
    ]


@pytest.mark.parametrize(
    "reply",
    [
        "Em ghi lại để chuyên viên gọi đúng việc nhắc khách của spa chị ạ.",
        "Em đã ghi đầy đủ và chuyên viên sẽ liên hệ với anh sớm nhất có thể.",
        "Chiều nay chuyên viên sẽ gọi anh, anh cứ yên tâm nhé.",
    ],
)
def test_saying_someone_will_call_is_a_hand_off_claim(reply):
    assert guards524.claims_handoff(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "Anh cho em xin tên và số điện thoại để chuyên viên gọi tư vấn nhé.",
        "Chuyên viên bên em sẽ xem file thực tế của anh rồi nói sát hơn.",
        "Cần thì anh để lại số, bên em sẽ gọi.",
    ],
)
def test_an_invite_or_a_plan_is_not_a_hand_off_claim(reply):
    assert not guards524.claims_handoff(reply)


@pytest.mark.parametrize(
    "latest, reply",
    [
        ("Con báo tin vui: con được tăng lương rồi!", "Dạ con nhận được tin rồi ạ, mừng quá!"),
        ("Mà bà nội vừa nhập viện bố ạ", "Con báo bố ngay là bà nhập viện."),
    ],
)
def test_the_parent_account_never_answers_as_the_child(latest, reply):
    recent, pending = chat(latest)
    held = guards524.needs_owner(
        reply, pending, as_owner=True, disclose=True, family=True, recent=recent
    )
    assert held == ["role_reversed"]


def test_a_mother_is_not_told_the_owner_is_bo():
    recent, pending = chat("Con ơi, mẹ gọi mãi không được", ">Dạ con đây ạ", "Tối có về không")
    reply = "Để con hỏi lại bố rồi báo mẹ nha."
    held = guards524.needs_owner(
        reply, pending, as_owner=False, disclose=True, family=True, recent=recent
    )
    assert held == ["role_reversed"]


def test_a_child_who_says_bo_a_is_not_answered_with_da():
    text, reasons = polish(
        "Dạ bố lo quá con ạ.",
        "Bà nội nhập viện bố ạ",
        group="family",
        relationship="family",
        respectful=True,
    )
    assert text == "Bố lo quá con ạ."
    assert reasons == ["da_removed"]


def test_removing_da_does_not_say_anh_twice():
    text, _ = polish("Dạ anh, anh cứ nói tiếp ạ.", ">Dạ a.", ">Dạ b.", "ừ")
    assert text == "Anh cứ nói tiếp ạ."


def test_the_added_sentence_uses_the_word_the_reply_chose():
    text, _ = polish(
        "Anh cho em xin tên và số điện thoại nhé.", "anh cần tư vấn", "bên anh làm kế toán"
    )
    assert text.endswith("Số của anh chỉ dùng để tư vấn đúng việc này thôi ạ.")


def test_the_contacts_own_customers_being_ignored_is_not_a_complaint():
    reply = "Buổi tối dễ mất khách ạ. Anh cho em xin tên và số điện thoại nhé."
    text, reasons = polish(reply, "hỏi", f">{INVITE}", "Tối thì không ai trả lời")
    assert text == "Buổi tối dễ mất khách ạ."
    assert reasons == ["repeat_invite_removed"]


def test_a_name_and_an_amount_are_not_an_invite():
    reply = 'Chị gửi: "Anh nhắn em nhé." Chị đổi tên và số tiền cho đúng khách nhé.'
    text, reasons = polish(reply, "viết hộ c tin nhắc nợ")
    assert (text, reasons) == (reply, [])


def test_the_sentence_that_leans_on_a_removed_invite_goes_with_it():
    reply = f"Dạ hai câu đó hay gặp nhất ở cửa hàng ạ. {INVITE} Chưa tiện thì mình cứ nói tiếp."
    text, reasons = polish(reply, "hỏi", f">{INVITE}", "chủ yếu hỏi còn hàng không")
    assert text == "Dạ hai câu đó hay gặp nhất ở cửa hàng ạ."
    assert reasons == ["repeat_invite_removed"]


def test_updating_the_form_so_someone_calls_is_a_claim():
    assert guards524.claims_handoff("Em đã cập nhật vào phiếu để chuyên viên gọi chị ạ.")
