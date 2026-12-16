"""Photos are shown to the model, videos get a heart, and personal replies go out at ~60 s
with "typing..." shown for as long as the reply takes to type (owner's requests 01/12/2026)."""

from datetime import timedelta

import httpx
import pytest
from django.test import override_settings
from django.utils import timezone

from apps.ai_engine import media, pipeline
from apps.ai_engine.llm import LLMImage, LLMMessage
from apps.ai_engine.llm.anthropic_provider import AnthropicProvider
from apps.ai_engine.models import AIReplyLog
from apps.ai_engine.prompt import attach_images, build_stable_prompt
from apps.memory import services as memory_services
from tests.factories import MessageFactory

pytestmark = pytest.mark.django_db
Outcome = AIReplyLog.Outcome
PHOTO = {"href": "https://f1.photo.talk.zdn.vn/a.jpg", "thumb": "https://f1.zdn.vn/t.jpg"}
IMAGE = LLMImage("image/jpeg", "aGVsbG8=")


def test_prompt_has_photo_and_latest_state_rules(tenant_a):
    text = build_stable_prompt(tenant_a)
    assert "read any text in it" in text
    assert "'Ơ, con gửi gì vậy?'" in text
    assert "Never write system labels such as [Khác]" in text
    assert "'con hết sốt rồi, khỏe rồi ạ'" in text
    assert "do not bring it up again" in text


def test_photo_is_attached_to_the_latest_turn(llm, inbound, monkeypatch):
    fetched = []

    def fake_fetch(url):
        fetched.append(url)
        return IMAGE

    monkeypatch.setattr(media, "fetch_image", fake_fetch)
    inbound("Bố xem nè")
    photo = inbound("", message_type="image", attachment=PHOTO)
    pipeline.process_inbound_message(photo.pk)
    last = llm.main.calls[0]["messages"][-1]
    assert last.images == (IMAGE,)
    assert "photo(s) the contact sent are attached" in last.content
    assert fetched == [PHOTO["href"]]


def test_unloadable_photo_falls_back_to_thumb_then_asks(llm, inbound, monkeypatch):
    calls = []
    monkeypatch.setattr(media, "fetch_image", lambda url: calls.append(url))
    photo = inbound("", message_type="image", attachment=PHOTO)
    pipeline.process_inbound_message(photo.pk)
    last = llm.main.calls[0]["messages"][-1]
    assert last.images == ()
    assert "could not be loaded" in last.content
    assert calls == [PHOTO["href"], PHOTO["thumb"]]


def test_some_photos_loaded(conversation, monkeypatch):
    first = MessageFactory(conversation=conversation, message_type="image", attachment=PHOTO)
    second = MessageFactory(
        conversation=conversation, message_type="image", attachment={"href": "https://x.zdn.vn/b"}
    )
    monkeypatch.setattr(media, "fetch_image", lambda url: IMAGE if url == PHOTO["href"] else None)
    turns = [LLMMessage("user", "[Ảnh]\n[Ảnh]")]
    out = attach_images(turns, [first, second])
    assert "only 1 of the 2 photos" in out[-1].content and len(out[-1].images) == 1


@override_settings(AI_VISION_ENABLED=False)
def test_vision_switch_off(conversation, monkeypatch):
    monkeypatch.setattr(media, "fetch_image", lambda url: pytest.fail("must not fetch"))
    photo = MessageFactory(conversation=conversation, message_type="image", attachment=PHOTO)
    out = attach_images([LLMMessage("user", "[Ảnh]")], [photo])
    assert "could not be loaded" in out[-1].content


def test_old_photos_are_not_resent(conversation, monkeypatch):
    monkeypatch.setattr(media, "fetch_image", lambda url: pytest.fail("must not fetch"))
    old = MessageFactory(conversation=conversation, message_type="image", attachment=PHOTO)
    reply = MessageFactory(conversation=conversation, direction="outbound", content="Đẹp quá")
    new = MessageFactory(conversation=conversation, content="Cảm ơn bố")
    turns = [LLMMessage("user", "[Ảnh]"), LLMMessage("assistant", "Đẹp"), LLMMessage("user", "x")]
    assert attach_images(turns, [old, reply, new]) == turns
    assert attach_images([], [old]) == []


def test_video_gets_a_heart_without_the_model(llm, inbound, monkeypatch):
    from apps.ai_engine import video as video_module

    monkeypatch.setattr(video_module, "download", lambda url, dest: False)  # cannot be opened
    monkeypatch.setattr(media, "fetch_image", lambda url: None)
    video = inbound("", message_type="video", attachment={"href": "https://v.zdn.vn/a.mp4"})
    run = pipeline.process_inbound_message(video.pk)
    assert run.outcome == Outcome.SENT and run.draft == "❤️"
    assert "video_heart" in run.reasons
    assert llm.main.calls == []


def test_video_with_a_question_goes_to_the_model(llm, inbound):
    inbound("", message_type="video")
    question = inbound("Bố thấy con nhảy được không?")
    pipeline.process_inbound_message(question.pk)
    assert llm.main.calls


def test_anthropic_message_with_images():
    plain = AnthropicProvider._message(LLMMessage("user", "Chào"))
    assert plain == {"role": "user", "content": "Chào"}
    blocks = AnthropicProvider._message(LLMMessage("user", "Xem nè", (IMAGE,)))["content"]
    assert blocks[0] == {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/jpeg", "data": "aGVsbG8="},
    }
    assert blocks[1] == {"type": "text", "text": "Xem nè"}


@pytest.mark.parametrize(
    "url,ok",
    [
        ("https://f21-zpc.zdn.vn/jpg/a.jpg", True),
        ("https://photo-stal-1.zadn.vn/a", True),
        ("https://zdn.vn/a", True),
        ("http://f1.zdn.vn/a", False),
        ("https://evilzdn.vn/a", False),
        ("https://169.254.169.254/latest", False),
        ("", False),
    ],
)
def test_only_zalo_media_hosts(url, ok):
    assert media.allowed_url(url) is ok


def _transport(handler):
    real = httpx.Client

    def make(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    return make


@pytest.mark.parametrize(
    "status,ctype,body,expected",
    [
        (200, "image/jpg", b"abc", LLMImage("image/jpeg", "YWJj")),
        (200, "image/png; q=1", b"abc", LLMImage("image/png", "YWJj")),
        (404, "image/png", b"abc", None),
        (200, "text/html", b"<html>", None),
        (200, "image/png", b"", None),
        (200, "image/png", b"x" * 20, None),  # over the size limit
    ],
)
@override_settings(AI_VISION_MAX_BYTES=10)
def test_fetch_image(monkeypatch, status, ctype, body, expected):
    handler = lambda request: httpx.Response(status, headers={"content-type": ctype}, content=body)  # noqa: E731
    monkeypatch.setattr(media.httpx, "Client", _transport(handler))
    assert media.fetch_image("https://f1.zdn.vn/a.jpg") == expected


def test_fetch_image_network_error_and_bad_host(monkeypatch):
    def boom(request):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(media.httpx, "Client", _transport(boom))
    assert media.fetch_image("https://f1.zdn.vn/a.jpg") is None
    assert media.fetch_image("https://example.com/a.jpg") is None


def test_memory_summariser_drops_resolved_worries():
    assert "drop a worry the contact has said is over" in memory_services.MEMORY_SYSTEM


# --- timing ---------------------------------------------------------------------------


@override_settings(AI_PERSONAL_REPLY_AT_SECONDS=60, ZALO_PERSONAL_MIN_REPLY_DELAY_SECONDS=5)
def test_legacy_fixed_delay_override_still_works():
    """AI_PERSONAL_REPLY_AT_SECONDS > 0 is the legacy V1/PR#28 behaviour: a fixed delay."""
    now = timezone.now()
    assert (
        pipeline._personal_human_delay("Dạ", received_at=now - timedelta(seconds=8), now=now) == 52
    )
    # The model was slow: still the minimum human delay, never instant.
    late = now - timedelta(seconds=90)
    assert pipeline._personal_human_delay("Dạ", received_at=late, now=now) == 5


_RANDOM_TIMING_SETTINGS = dict(
    AI_PERSONAL_REPLY_PACE_BY_LENGTH=False,  # the V4.5/V5.9 ranges, kept behind the V5.13 flag
    AI_PERSONAL_REPLY_AT_SECONDS=0,
    AI_PERSONAL_REPLY_SINGLE_MIN_SECONDS=5,
    AI_PERSONAL_REPLY_SINGLE_MAX_SECONDS=10,
    AI_PERSONAL_REPLY_THOUGHT_MIN_SECONDS=120,
    AI_PERSONAL_REPLY_THOUGHT_MAX_SECONDS=300,
    AI_PERSONAL_REPLY_STRANGER_MIN_SECONDS=20,
    AI_PERSONAL_REPLY_THOUGHT_CHAR_THRESHOLD=80,
    ZALO_PERSONAL_MIN_REPLY_DELAY_SECONDS=5,
)


@override_settings(**_RANDOM_TIMING_SETTINGS)
def test_single_short_reply_is_5_to_10_seconds():
    """V4.5 (bộ não mục 5.1 hàng 8): random delay instead of a fixed second."""
    now = timezone.now()
    for _ in range(20):
        wait = pipeline._personal_human_delay("Dạ", received_at=now, now=now)
        assert 5 <= wait <= 10


@override_settings(**_RANDOM_TIMING_SETTINGS)
def test_reply_that_needed_thought_is_2_to_5_minutes():
    long_text = (
        "Để mình xem lại rồi trả lời con kỹ hơn nhé, chuyện này cần suy nghĩ thêm một chút "
        "trước khi mình nói."
    )
    assert len(long_text) > 80
    now = timezone.now()
    for _ in range(20):
        wait = pipeline._personal_human_delay(long_text, received_at=now, now=now)
        assert 120 <= wait <= 300


@override_settings(**_RANDOM_TIMING_SETTINGS)
def test_stranger_never_gets_a_reply_sooner_than_20_seconds():
    now = timezone.now()
    for _ in range(20):
        wait = pipeline._personal_human_delay("Dạ", received_at=now, now=now, is_stranger=True)
        assert wait >= 20


@override_settings(**_RANDOM_TIMING_SETTINGS)
def test_never_sooner_than_the_minimum_human_delay():
    late = timezone.now() - timedelta(minutes=10)
    assert pipeline._personal_human_delay("Dạ", received_at=late) == 5


@override_settings(
    AI_PERSONAL_REPLY_PACE_BY_LENGTH=False,
    ZALO_PERSONAL_TYPING_CHARS_PER_SECOND=6,
    ZALO_PERSONAL_TYPING_PULSE_SECONDS=5,
)
def test_typing_starts_by_reply_length():
    assert pipeline.typing_plan("❤️", 52) == [50]  # short reply: a short "typing..."
    assert pipeline.typing_plan("x" * 120, 52) == [32, 37, 42, 47]  # 20 s of typing
    assert pipeline.typing_plan("x" * 900, 52)[0] == 0  # long poem: typing the whole wait
    assert pipeline.typing_plan("x", 0) == []


@override_settings(AI_PERSONAL_REPLY_AT_SECONDS=60)
def test_personal_reply_schedules_typing_then_send(
    llm, inbound, monkeypatch, django_capture_on_commit_callbacks
):
    from apps.ai_engine.tasks import retry_auto_reply, show_typing
    from apps.channels.models import Channel

    monkeypatch.setattr(Channel, "is_personal", property(lambda self: True))
    typed, sends, shown = [], [], []
    monkeypatch.setattr(show_typing, "apply_async", lambda args, countdown: typed.append(countdown))
    monkeypatch.setattr(
        retry_auto_reply, "apply_async", lambda args, countdown: sends.append(countdown)
    )
    monkeypatch.setattr(pipeline, "_show_typing", lambda conversation: shown.append(1))
    llm.reply("x" * 900)
    message = inbound()
    with django_capture_on_commit_callbacks(execute=True):
        run = pipeline.process_inbound_message(message.pk)
    assert run.outcome == Outcome.RETRY_SCHEDULED
    assert sends and 55 <= sends[0] <= 60
    assert shown == [1]  # a long reply: "typing..." starts right away
    assert typed and typed[-1] < sends[0]

    # Pulses stop once the reply is gone or a newer message superseded it.
    assert pipeline.show_typing_for(run) is True
    assert show_typing(run.pk) is True
    inbound("Bố ơi")
    assert pipeline.show_typing_for(run) is False
    AIReplyLog.objects.filter(pk=run.pk).update(outcome=Outcome.SENT)
    assert show_typing(run.pk) is False
    assert show_typing(999999) is False
