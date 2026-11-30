"""Human touch (owner's requests 01/12/2026): reactions on the contact's message, stickers,
time of day, and the shared "talk like a real person" rules for every channel."""

import importlib
from datetime import datetime

import pytest
from django.test import override_settings
from django.utils import timezone

from apps.ai_engine import pipeline
from apps.ai_engine.models import AIControl, AIReplyLog
from apps.ai_engine.prompt import (
    REACTIONS,
    REPLY_SCHEMA,
    build_stable_prompt,
    build_volatile_prompt,
    part_of_day,
)
from apps.channels.models import Channel
from apps.conversations.models import Message
from apps.memory.services import get_context

# By dotted path: the AI engine (and its tests) must not import the isolated provider directly.
FakePersonalAdapter = importlib.import_module(
    "apps.channels.providers.personal_unofficial.fake"
).FakePersonalAdapter
pytestmark = pytest.mark.django_db
Outcome = AIReplyLog.Outcome


@pytest.fixture(autouse=True)
def _fake():
    FakePersonalAdapter.reset()
    yield
    FakePersonalAdapter.reset()


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(Channel, "is_personal", property(lambda self: True))
    monkeypatch.setattr(pipeline, "_personal_human_delay", lambda text, **kw: 0)


def test_rules_apply_to_every_style(tenant_a):
    for style in ("natural", "strict"):
        AIControl.objects.update_or_create(tenant=tenant_a, defaults={"handoff_style": style})
        text = build_stable_prompt(tenant_a)
        assert "they are not templates" in text
        assert "Read abbreviations, teen-speak" in text
        assert "Pace the chat by the contact's mood and energy" in text
        assert "Traffic safety rule" in text
        assert "thượng lộ bình an" in text
        assert "Reactions (field 'reaction')" in text


def test_schema_has_reaction_and_sticker():
    assert REPLY_SCHEMA["properties"]["reaction"]["enum"] == ["none", *REACTIONS]
    assert {"reaction", "sticker"} <= set(REPLY_SCHEMA["required"])


def test_extras_parsing():
    assert pipeline._extras('{"reaction": "haha", "sticker": "  vui   quá "}') == (
        "haha",
        "vui quá",
    )
    assert pipeline._extras('{"reaction": "boom"}') == ("", "")
    assert pipeline._extras("not json") == ("", "")
    assert pipeline._extras("[1]") == ("", "")


@pytest.mark.parametrize(
    "hour,label",
    [
        (2, "khuya"),
        (6, "sáng sớm"),
        (10, "buổi sáng"),
        (12, "trưa"),
        (15, "chiều"),
        (20, "tối"),
        (23, "đêm"),
    ],
)
def test_part_of_day(hour, label):
    assert label in part_of_day(datetime(2026, 12, 1, hour, 0))


def test_volatile_prompt_gives_the_time_of_the_latest_message(inbound, conversation):
    msg = inbound("Con đi ngủ đây")
    sent = timezone.make_aware(datetime(2026, 12, 1, 2, 15))
    Message.objects.filter(pk=msg.pk).update(zalo_timestamp=sent)
    text = build_volatile_prompt(conversation, get_context(conversation), now=sent)
    assert "Contact's latest message sent at: 2026-12-01 02:15, late at night (khuya)" in text


def test_reaction_only_reply_on_personal_zalo(llm, inbound, personal):
    llm.reply("", reaction="heart")
    msg = inbound("Vâng ạ, cảm ơn mẹ", zalo_message_id="m1", zalo_cli_message_id="c1")
    run = pipeline.process_inbound_message(msg.pk)
    assert run.outcome == Outcome.SENT and "reaction_only" in run.reasons
    assert "reaction:heart" in run.reasons
    assert FakePersonalAdapter.reactions[0][2:] == ("m1", "c1", "/-heart")
    assert FakePersonalAdapter.sent == []
    assert run.output_message is None


def test_reaction_and_sticker_with_text(llm, inbound, personal):
    llm.reply("Haha con lém lỉnh quá 😆", reaction="haha", sticker="haha")
    msg = inbound("Con trốn học đi ăn kem nè", zalo_message_id="m2", zalo_cli_message_id="c2")
    run = pipeline.process_inbound_message(msg.pk)
    assert run.outcome == Outcome.SENT
    assert run.reaction == "haha" and run.sticker == "haha"
    assert {"reaction:haha", "sticker"} <= set(run.reasons)
    assert FakePersonalAdapter.stickers[0][2] == "haha"
    sticker = Message.objects.get(message_type="sticker")
    assert sticker.direction == "outbound" and sticker.content == "haha" and sticker.is_ai_generated


@override_settings(AI_STICKERS_ENABLED=False)
def test_sticker_switch_off(llm, inbound, personal):
    llm.reply("Haha", reaction="none", sticker="haha")
    run = pipeline.process_inbound_message(inbound("Kể chuyện vui nè").pk)
    assert run.sticker == "" and FakePersonalAdapter.stickers == []


def test_no_reaction_without_zalo_ids(llm, inbound, personal):
    llm.reply("Dạ", reaction="heart")
    run = pipeline.process_inbound_message(inbound("Cảm ơn nhé").pk)
    assert run.outcome == Outcome.SENT and "reaction:heart" not in run.reasons
    assert FakePersonalAdapter.reactions == []


def test_reaction_failure_never_breaks_the_reply(llm, inbound, personal, monkeypatch):
    def boom(*args):
        raise RuntimeError("sidecar hiccup")

    monkeypatch.setattr(FakePersonalAdapter, "react", boom)
    monkeypatch.setattr(FakePersonalAdapter, "send_sticker", boom)
    llm.reply("Dạ", reaction="heart", sticker="haha")
    msg = inbound("Cảm ơn", zalo_message_id="m3", zalo_cli_message_id="c3")
    run = pipeline.process_inbound_message(msg.pk)
    assert run.outcome == Outcome.SENT and "sticker" not in run.reasons


def test_sticker_not_found(llm, inbound, personal, monkeypatch):
    monkeypatch.setattr(FakePersonalAdapter, "send_sticker", lambda *a: "")
    llm.reply("Dạ", sticker="xyz")
    run = pipeline.process_inbound_message(inbound("Hi").pk)
    assert run.outcome == Outcome.SENT and "sticker" not in run.reasons


def test_without_personal_provider(llm, inbound, personal, monkeypatch):
    monkeypatch.setattr(pipeline, "_personal_adapter", lambda: None)
    llm.reply("Dạ", reaction="heart", sticker="haha")
    msg = inbound("Cảm ơn", zalo_message_id="m4", zalo_cli_message_id="c4")
    run = pipeline.process_inbound_message(msg.pk)
    assert run.outcome == Outcome.SENT and run.reasons[-1] != "sticker"


def test_reaction_becomes_emoji_on_channels_without_reactions(llm, inbound):
    llm.reply("", reaction="heart", sticker="haha")
    run = pipeline.process_inbound_message(inbound("Cảm ơn shop").pk)
    assert run.outcome == Outcome.SENT and run.draft == "❤️" and run.sticker == ""


def test_reaction_only_waiting_for_approval_shows_the_emoji(llm, inbound, conversation):
    conversation.contact.reply_permission = "need_approval"
    conversation.contact.save()
    AIControl.objects.create(tenant=conversation.tenant, handoff_style="strict")
    llm.reply("", reaction="pray", needs_human=True, handoff_reason="other")
    run = pipeline.process_inbound_message(inbound("Mẹ em mới mất").pk)
    assert run.outcome in (Outcome.ESCALATED, Outcome.NEED_APPROVAL)
    assert run.approval.proposed_response == "🙏" and run.draft == "🙏"


def test_empty_draft_without_reaction_goes_to_a_person(llm, inbound, conversation, personal):
    run = AIReplyLog.objects.create(
        tenant=conversation.tenant,
        conversation=conversation,
        inbound_message=inbound("Alo"),
        outcome=Outcome.RETRY_SCHEDULED,
        decision="auto_reply",
        draft="",
    )
    result = pipeline.send_auto_reply(run, delayed=True)
    assert result.outcome == Outcome.NEED_APPROVAL and "empty" in result.reasons


def test_video_gets_a_real_heart_on_personal_zalo(llm, inbound, personal):
    video = inbound("", message_type="video", zalo_message_id="v1", zalo_cli_message_id="cv1")
    run = pipeline.process_inbound_message(video.pk)
    assert run.outcome == Outcome.SENT and "reaction_only" in run.reasons
    assert FakePersonalAdapter.reactions[0][4] == "/-heart"
    assert llm.main.calls == []
