"""Bộ não V5.0 (07/12/2026): prompt layout by part, consulting core only on consultant
channels, and the jobs V5.0 gives the code (Phần 0.5): format check, phone flag, contact group,
returning contact, consultant reply delay cap."""

import json
from datetime import timedelta

import pytest
from django.conf import settings
from django.test import override_settings
from django.utils import timezone

from apps.ai_engine import brain, pipeline, style
from apps.ai_engine.llm import LLMError
from apps.ai_engine.models import AIReplyLog
from apps.ai_engine.prompt import (
    build_stable_prompt,
    build_volatile_prompt,
    contact_group,
    phone_status,
    returning_gap,
    sales_stage,
)
from apps.channels.models import Channel
from apps.conversations.models import Message
from apps.memory.services import MemoryContext
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory

pytestmark = pytest.mark.django_db
NAME = "AI - Trợ lý Thầy Sơn"
IN, OUT = Message.Direction.INBOUND, Message.Direction.OUTBOUND


@pytest.fixture
def consult_channel(tenant_a):
    return ChannelFactory(
        tenant=tenant_a,
        channel_type="zalo_personal",
        config={"speak_as": "consultant", "assistant_name": NAME},
    )


def _conv(channel, relationship="customer", *messages):
    contact = ContactFactory(channel=channel, relationship_type=relationship)
    conv = ConversationFactory(contact=contact, channel=channel)
    for direction, text in messages:
        MessageFactory(conversation=conv, content=text, direction=direction)
    return conv


# --- prompt layout -----------------------------------------------------------------------


def test_prompt_is_grouped_by_v5_parts(tenant_a):
    text = build_stable_prompt(tenant_a)
    for title in (
        f"### Phần 1. Root principles (bộ não Zalo AI {brain.BRAIN_VERSION})",
        "### Phần 2. Who is writing",
        "### Phần 3. Each turn",
        "### Phần 4. Identity and pronouns",
        "### Phần 6. Format and writing",
        "### Phần 8. Sources, prices, no invention",
        "### Phần 17. Safety and boundaries",
    ):
        assert title in text
    assert "When two rules clash, the higher level wins" in text
    assert "at most 5 lines and 90 words" in text


def test_consulting_core_only_on_consultant_channel(tenant_a, consult_channel):
    consultant = build_stable_prompt(tenant_a, consult_channel)
    owner = build_stable_prompt(tenant_a, ChannelFactory(tenant=tenant_a))
    for phrase in (
        "Phần 9-16. Consulting customers on this account",
        "S5 Ask for contact",
        "Seven pillars, asked in no fixed order",
        "Readiness score, only from what the customer actually said",
        "only when all four hold",
        "Never read the phone number back",
        "handoff_C12 an existing customer with a problem",
        "Never deny being an AI on this account",
    ):
        assert phrase in consultant
        assert phrase not in owner
    # V5.0 4.2.6: the "owner is busy" line is for the owner's own account only.
    assert "Say the owner is busy" not in consultant
    assert "Say the owner is busy" in owner
    # Owner pronoun rules speak for the owner: not on the consultant account.
    assert "keep exactly the pairing already used" not in consultant


def test_consulting_rules_use_the_channel_owner_title(tenant_a):
    channel = ChannelFactory(
        tenant=tenant_a, config={"speak_as": "consultant", "assistant_name": "AI - Trợ lý Cô Lan"}
    )
    prompt = build_stable_prompt(tenant_a, channel)
    assert "say you are passing it on to Cô Lan" in prompt
    assert "Thầy Sơn" not in prompt


# --- code-side flags in the volatile prompt ------------------------------------------------


def test_phone_status():
    assert phone_status(["số em 0912 345 678"]) == "valid"
    assert phone_status(["số em 0912 345"]) == "malformed"
    assert phone_status(["học phí bao nhiêu", "lớp 30 người"]) == ""
    assert phone_status([]) == ""


def test_sales_line_flags_a_malformed_number(consult_channel):
    conv = _conv(consult_channel, "customer", (IN, "anh gọi em số 09123 4567 nhé"))
    line = sales_stage(conv)
    assert "SỐ_SAI_ĐỊNH_DẠNG" in line and "ask them once" in line
    conv = _conv(consult_channel, "customer", (IN, "số em 0912345678"))
    assert "SỐ_HỢP_LỆ" in sales_stage(conv)


def test_contact_group(consult_channel, tenant_a):
    assert contact_group(_conv(consult_channel, "family")).startswith("N ")
    assert contact_group(_conv(consult_channel, "friend")).startswith("B ")
    assert contact_group(_conv(consult_channel, "customer", (IN, "chào"))).startswith("K1")
    busy = _conv(consult_channel, "customer", (IN, "a"), (OUT, "b"), (IN, "c"), (IN, "d"))
    assert contact_group(busy).startswith("K2")
    # Unknown contacts may be anyone (X, D, M...): the model decides.
    assert contact_group(_conv(consult_channel, "unknown", (IN, "hi"))) == ""
    # On the owner's own account customers are not consulted by stage.
    main = ChannelFactory(tenant=tenant_a)
    assert contact_group(_conv(main, "customer", (IN, "hi"))) == ""
    # Family by how they talk beats a "customer" label.
    family = _conv(consult_channel, "customer", (IN, "Mẹ đây con ơi, con nhận được chưa"))
    assert contact_group(family).startswith("N ")
    volatile = build_volatile_prompt(family, MemoryContext())
    assert "Contact group: N (family)" in volatile


def test_returning_contact_after_72_hours(consult_channel):
    conv = _conv(consult_channel, "customer")
    now = timezone.now()
    old = MessageFactory(conversation=conv, content="lần trước", direction=IN)
    reply = MessageFactory(conversation=conv, content="dạ", direction=OUT)
    new = MessageFactory(conversation=conv, content="em quay lại đây", direction=IN)
    Message.objects.filter(pk=new.pk).update(created_at=now, zalo_timestamp=now)
    Message.objects.filter(pk=old.pk).update(
        created_at=now - timedelta(days=4), zalo_timestamp=now - timedelta(days=4)
    )
    Message.objects.filter(pk=reply.pk).update(
        created_at=now - timedelta(days=4), zalo_timestamp=now - timedelta(days=4)
    )
    recent = [Message.objects.get(pk=m.pk) for m in (old, reply, new)]
    assert returning_gap(recent).days == 4
    volatile = build_volatile_prompt(conv, MemoryContext(recent=recent))
    assert "Returning contact: their previous message was 4 days ago" in volatile
    Message.objects.filter(pk=old.pk).update(
        created_at=now - timedelta(hours=5), zalo_timestamp=now - timedelta(hours=5)
    )
    recent = [Message.objects.get(pk=m.pk) for m in (old, reply, new)]
    assert returning_gap(recent) is None
    assert returning_gap(recent[-1:]) is None


# --- format check (style.py) ---------------------------------------------------------------


def test_clean_removes_markdown_dashes_and_labels():
    assert style.clean("**Dạ** em gửi — anh xem nhé") == "Dạ em gửi, anh xem nhé"
    assert style.clean("## Tiêu đề\nGiá từ 5–10 triệu") == "Tiêu đề\nGiá từ 5 đến 10 triệu"
    assert style.clean("[Ảnh] Đẹp quá") == "Đẹp quá"
    assert style.clean("AI - Trợ lý Thầy Sơn") == "AI - Trợ lý Thầy Sơn"
    assert style.clean("") == ""


def test_faults():
    assert style.faults("Dạ em chào anh. Anh cần gì ạ?") == []
    assert style.faults("Anh khỏe không? Dạo này sao?") == ["2 câu hỏi (tối đa 1)"]
    assert style.faults("Anh cần gì ạ? Em ở đây nhé") == ["câu hỏi không nằm ở cuối tin"]
    assert style.faults("Xem https://x.vn/?a=1 nhé") == []
    long = " ".join(["chữ"] * 95)
    assert style.faults(long) == ["95 từ (tối đa 90)"]
    assert style.faults("\n".join("dòng" for _ in range(6))) == ["6 dòng (tối đa 5)"]


class _Fixer:
    def __init__(self, reply="", error=False):
        self.reply, self.error, self.calls = reply, error, 0

    def generate(self, *args, **kwargs):
        self.calls += 1
        if self.error:
            raise LLMError("down")
        from apps.ai_engine.llm.base import LLMResult

        return LLMResult(text=json.dumps({"reply": self.reply}), model="m", provider="mock")


TWO_QUESTIONS = "Anh khỏe không? Dạo này công việc sao rồi?"


def test_polish_rewrites_once_when_better(tenant_a):
    fixer = _Fixer("Dạo này anh khỏe không ạ?")
    text, reasons = style.polish(TWO_QUESTIONS, "{}", "chào em", fixer, tenant_a)
    assert text == "Dạo này anh khỏe không ạ?" and reasons == ["format_fixed"]
    assert fixer.calls == 1


def test_polish_keeps_original_when_rewrite_is_not_better(tenant_a):
    for fixer in (_Fixer(TWO_QUESTIONS), _Fixer(""), _Fixer(error=True)):
        text, reasons = style.polish(TWO_QUESTIONS, "{}", "", fixer, tenant_a)
        assert text == TWO_QUESTIONS and reasons == ["format_faults"]


def test_polish_skips_poems_songs_and_asked_for_long_answers(tenant_a):
    fixer = _Fixer("x")
    long = "\n".join(f"Câu thơ số {i}" for i in range(8))
    poem = json.dumps({"poem": {"form": "luc_bat", "lines": ["a"]}})
    assert style.polish(long, poem, "", fixer, tenant_a) == (long, [])
    song = json.dumps({"song": {"sections": [{"name": "Verse", "lines": ["a"]}]}})
    assert style.polish(long, song, "", fixer, tenant_a) == (long, [])
    assert style.polish(long, "{}", "giải thích chi tiết giúp em", fixer, tenant_a) == (long, [])
    assert style.polish("", "{}", "", fixer, tenant_a) == ("", [])
    assert fixer.calls == 0
    with override_settings(AI_FORMAT_CHECK_ENABLED=False):
        assert style.polish("**a**", "{}", "", fixer, tenant_a) == ("**a**", [])


def test_pipeline_cleans_the_reply(llm, inbound):
    llm.reply("**Dạ** em chào anh — anh cần gì ạ?")
    run = pipeline.process_inbound_message(inbound().pk)
    assert run.draft == "Dạ em chào anh, anh cần gì ạ?"
    assert "format_cleaned" in run.reasons


# --- reply delay cap on consultant channels (Phần 5.2.4) -----------------------------------


def _send_with_delay(tenant, monkeypatch, capture, relationship, n_inbound, delay):
    from apps.ai_engine.tasks import retry_auto_reply

    monkeypatch.setattr(Channel, "is_personal", property(lambda self: True))
    monkeypatch.setattr(pipeline, "_personal_human_delay", lambda text, **kw: delay)
    delays = []
    monkeypatch.setattr(
        retry_auto_reply, "apply_async", lambda args, countdown: delays.append(countdown)
    )
    channel = ChannelFactory(
        tenant=tenant,
        status="active",
        mode="auto",
        config={"speak_as": "consultant", "assistant_name": NAME},
    )
    contact = ContactFactory(
        channel=channel, relationship_type=relationship, reply_permission="auto_reply"
    )
    conv = ConversationFactory(contact=contact, channel=channel)
    message = None
    for i in range(n_inbound):
        message = MessageFactory(conversation=conv, content=f"tin {i}", direction=IN)
    with capture(execute=True):
        run = pipeline.process_inbound_message(message.pk)
    return run, delays


def test_consultant_delay_is_capped_mid_consultation(
    llm, tenant_a, monkeypatch, django_capture_on_commit_callbacks
):
    run, delays = _send_with_delay(
        tenant_a, monkeypatch, django_capture_on_commit_callbacks, "customer", 2, 240
    )
    assert isinstance(run, AIReplyLog)
    assert "consult_delay_cap" in run.reasons and delays == [
        settings.AI_CONSULTANT_MAX_DELAY_SECONDS
    ]


def test_consultant_delay_not_capped_for_family_or_first_message(
    llm, tenant_a, monkeypatch, django_capture_on_commit_callbacks
):
    run, delays = _send_with_delay(
        tenant_a, monkeypatch, django_capture_on_commit_callbacks, "family", 3, 240
    )
    assert "consult_delay_cap" not in run.reasons and delays == [240]
    run, delays = _send_with_delay(
        tenant_a, monkeypatch, django_capture_on_commit_callbacks, "customer", 1, 240
    )
    assert "consult_delay_cap" not in run.reasons and delays == [240]
