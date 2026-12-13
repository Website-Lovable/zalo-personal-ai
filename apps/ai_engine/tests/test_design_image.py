"""Image design in the reply pipeline (anh Sơn 06/12/2026: "giỏi thiết kế ảnh")."""

import importlib
import json

import pytest
from django.test import override_settings

from apps.ai_engine import pipeline
from apps.ai_engine.models import AIReplyLog
from apps.ai_engine.prompt import REPLY_SCHEMA, build_stable_prompt, build_volatile_prompt
from apps.channels.models import Channel
from apps.conversations.models import Message
from apps.design.models import DesignImage
from apps.design.rules import AVAILABLE, UNAVAILABLE
from apps.memory.services import get_context
from common.models import AuditLog

FakePersonalAdapter = importlib.import_module(
    "apps.channels.providers.personal_unofficial.fake"
).FakePersonalAdapter
pytestmark = pytest.mark.django_db
Outcome = AIReplyLog.Outcome
CARD = {
    "kind": "card",
    "scene": "pink peonies and soft bokeh, watercolor",
    "title": "Chúc mừng sinh nhật Mẹ",
    "text": "Chúc mẹ luôn mạnh khoẻ, vui vẻ.\nCon thương mẹ nhiều!",
}


@pytest.fixture(autouse=True)
def _fake():
    FakePersonalAdapter.reset()
    yield
    FakePersonalAdapter.reset()


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(Channel, "is_personal", property(lambda self: True))
    monkeypatch.setattr(pipeline, "_personal_human_delay", lambda text, **kw: 0)


def _run(
    llm,
    inbound,
    capture,
    text="Con làm thiệp tặng mẹ nè 🥰",
    image=CARD,
    ask="Làm thiệp mừng sinh nhật mẹ đi con",
):
    llm.reply(text, image=image)
    with capture(execute=True):
        return pipeline.process_inbound_message(inbound(ask).pk)


def test_schema_and_rule(tenant_a):
    assert "image" in REPLY_SCHEMA["required"]
    assert REPLY_SCHEMA["properties"]["image"]["properties"]["kind"]["enum"][0] == "none"
    assert "Image design (field 'image')" in build_stable_prompt(tenant_a)


def test_card_is_drawn_and_sent_after_the_text(
    llm, inbound, personal, django_capture_on_commit_callbacks
):
    run = _run(llm, inbound, django_capture_on_commit_callbacks)
    assert run.outcome == Outcome.SENT and "image" in run.reasons
    text = Message.objects.get(direction="outbound", message_type="text")
    assert text.content.startswith("Con làm thiệp")
    _, thread, jpeg, width, height = FakePersonalAdapter.images[0]
    assert jpeg[:2] == b"\xff\xd8" and (width, height) == (1080, 1350)
    design = DesignImage.objects.get()
    assert design.status == "sent" and design.provider == "template"
    assert bytes(design.image) == jpeg  # copy kept for the dashboard library
    assert design.tenant_id == run.tenant_id and design.reply_log_id == run.pk
    picture = Message.objects.get(message_type="image")
    assert picture.pk > text.pk  # the picture follows the text
    assert picture.direction == "outbound" and picture.is_ai_generated
    assert "Chúc mừng sinh nhật Mẹ" in picture.content
    assert AuditLog.objects.filter(action="design.image_sent").exists()


def test_no_image_when_kind_none(llm, inbound, personal, django_capture_on_commit_callbacks):
    run = _run(llm, inbound, django_capture_on_commit_callbacks, image={**CARD, "kind": "none"})
    assert run.outcome == Outcome.SENT and "image" not in run.reasons
    assert not DesignImage.objects.exists() and FakePersonalAdapter.images == []


def test_forbidden_content_is_blocked(llm, inbound, personal, django_capture_on_commit_callbacks):
    bad = {**CARD, "scene": "realistic portrait of a famous singer"}
    run = _run(llm, inbound, django_capture_on_commit_callbacks, image=bad)
    assert run.outcome == Outcome.SENT  # the text still goes out
    assert DesignImage.objects.get().status == "blocked"
    assert FakePersonalAdapter.images == []


@override_settings(AI_IMAGE_DAILY_LIMIT_PER_CONTACT=1)
def test_daily_limit_per_contact(
    llm, inbound, personal, conversation, django_capture_on_commit_callbacks
):
    _run(llm, inbound, django_capture_on_commit_callbacks)
    assert AVAILABLE not in build_volatile_prompt(conversation, get_context(conversation))
    assert UNAVAILABLE in build_volatile_prompt(conversation, get_context(conversation))
    _run(llm, inbound, django_capture_on_commit_callbacks, ask="Làm thêm tấm nữa đi")
    assert list(DesignImage.objects.values_list("status", flat=True)) == ["over_limit", "sent"]
    assert len(FakePersonalAdapter.images) == 1


def test_volatile_note_only_on_personal(conversation, monkeypatch):
    assert build_volatile_prompt(conversation, get_context(conversation)).count("Image design") == 0
    monkeypatch.setattr(Channel, "is_personal", property(lambda self: True))
    assert AVAILABLE in build_volatile_prompt(conversation, get_context(conversation))
    with override_settings(AI_IMAGE_ENABLED=False):
        assert "Image design" not in build_volatile_prompt(conversation, get_context(conversation))


def test_draft_for_approval_gets_no_image(
    llm, inbound, personal, django_capture_on_commit_callbacks
):
    llm.reply("Dạ giá khoá học là ...", image=CARD, needs_human=True)
    with django_capture_on_commit_callbacks(execute=True):
        run = pipeline.process_inbound_message(inbound("Giá khoá học bao nhiêu?").pk)
    assert run.outcome != Outcome.SENT
    assert not DesignImage.objects.exists() and FakePersonalAdapter.images == []


def test_stop_switch_before_drawing_drops_the_image(
    llm, inbound, personal, conversation, monkeypatch, django_capture_on_commit_callbacks
):
    from apps.design import services

    monkeypatch.setattr(services, "make_and_send", services.make_and_send)
    llm.reply("Con làm thiệp nè", image=CARD)
    run = pipeline.process_inbound_message(inbound("Làm thiệp đi con").pk)  # callbacks not run
    design = DesignImage.objects.get(reply_log=run)
    assert design.status == "pending"
    from apps.permissions import checker

    monkeypatch.setattr(checker, "skip_reason", lambda conv, **kw: "emergency_stop")
    assert services.make_and_send(design.pk).status == "dropped"
    assert FakePersonalAdapter.images == []


def test_parse_request_is_tolerant():
    from apps.design.services import parse_request

    assert parse_request("not json") == {}
    assert parse_request(json.dumps({"image": None})) == {}
    assert parse_request(json.dumps({"image": {"kind": "selfie"}})) == {}
    got = parse_request(json.dumps({"image": {"kind": "Poem", "scene": " a  b ", "title": "T"}}))
    assert got == {"use_photo": False, "kind": "poem", "scene": "a b", "title": "T", "text": ""}


def test_poster_uses_the_poem_of_the_reply():
    from apps.design.services import parse_request

    data = {
        "image": {"kind": "poem", "scene": "books", "title": "Mừng 20/11", "text": "cũ"},
        "poem": {"form": "luc_bat", "lines": ["Mừng ngày Nhà giáo cô ơi", "Con xin ..."]},
    }
    assert parse_request(json.dumps(data))["text"] == "Mừng ngày Nhà giáo cô ơi\nCon xin ..."
    data["image"]["kind"] = "card"
    assert parse_request(json.dumps(data))["text"] == "cũ"


def test_polished_verse_goes_on_the_poster():
    import json

    from apps.ai_engine import pipeline

    data = json.dumps({"poem": {"form": "luc_bat", "lines": ["a b", "c d"]}})
    before = "Con tặng mẹ nè\na b\nc d\nThương mẹ"
    after = "Con tặng mẹ nè\nx y\nz w\nk\nThương mẹ"
    assert pipeline._polished_verse(before, after, data) == "x y\nz w\nk"
    assert pipeline._polished_verse("khác", after, data) == ""
