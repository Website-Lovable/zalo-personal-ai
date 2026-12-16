"""Bộ não V5.13 (anh Sơn 16/12/2026): reply pace follows the reply length, like a person typing.

"gửi quá nhanh ... nhiều chữ lâu, ít chữ thì nhanh ... tạo ảnh, làm thơ thì lâu hơn chút ...
để người dùng có cảm giác là Zalo bot đang soạn tin nhắn để họ chờ đợi".
"""

from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.test import override_settings
from django.utils import timezone

from apps.ai_engine import brain, pipeline
from apps.ai_engine.models import AIReplyLog

SHORT = "Dạ vâng ạ"
LONG = (
    "Dạ em cảm ơn anh đã chia sẻ, khóa học bên em có lộ trình rõ ràng cho đội 20 người, em gửi "
    "anh tóm tắt ba buổi đầu nhé, mỗi buổi có bài tập thực hành ngay trên công việc của anh."
)
FIXED = dict(  # no randomness: read 3 s, 5 characters a second, heavy +10 s
    AI_PERSONAL_REPLY_READ_MIN_SECONDS=3,
    AI_PERSONAL_REPLY_READ_MAX_SECONDS=3,
    AI_PERSONAL_REPLY_JITTER=0,
    AI_PERSONAL_REPLY_HEAVY_EXTRA_MIN_SECONDS=10,
    AI_PERSONAL_REPLY_HEAVY_EXTRA_MAX_SECONDS=10,
)


def test_brain_version_is_v513():
    assert brain.version_at_least("V5.13")
    doc = (Path(settings.BASE_DIR) / "docs" / "BO_NAO_ZALO_AI.md").read_text(encoding="utf-8")
    assert "## Bổ sung V5.13" in doc


def test_defaults():
    assert settings.AI_PERSONAL_REPLY_PACE_BY_LENGTH is True
    assert settings.AI_PERSONAL_REPLY_CHARS_PER_SECOND == 5
    assert settings.AI_PERSONAL_REPLY_MAX_SECONDS == 60
    assert settings.AI_PERSONAL_REPLY_HEAVY_MAX_SECONDS == 90
    assert settings.AI_CONSULTANT_MAX_DELAY_SECONDS == 60


@override_settings(**FIXED)
def test_wait_grows_with_the_number_of_characters():
    now = timezone.now()
    short = pipeline._personal_human_delay(SHORT, received_at=now, now=now)
    long = pipeline._personal_human_delay(LONG, received_at=now, now=now)
    assert short == round(3 + len(SHORT) / 5)  # ~5 s
    assert long == round(3 + len(LONG) / 5)  # ~40 s
    assert long > short * 5
    huge = pipeline._personal_human_delay("x" * 2000, received_at=now, now=now)
    assert huge == 60  # never more than a minute


def test_wait_is_a_little_random():
    now = timezone.now()
    waits = {pipeline._personal_human_delay(LONG, received_at=now, now=now) for _ in range(40)}
    base = len(LONG) / 5
    assert len(waits) > 3
    assert all(2 + base * 0.8 - 1 <= w <= 4 + base * 1.2 + 1 for w in waits)


@override_settings(**FIXED)
def test_heavy_work_waits_a_bit_longer():
    now = timezone.now()
    plain = pipeline._personal_human_delay(SHORT, received_at=now, now=now)
    heavy = pipeline._personal_human_delay(SHORT, received_at=now, now=now, heavy=True)
    assert heavy == plain + 10
    capped = pipeline._personal_human_delay("x" * 2000, received_at=now, now=now, heavy=True)
    assert capped == 90


@override_settings(**FIXED)
def test_model_time_counts_but_typing_still_shows_after_the_draft():
    now = timezone.now()
    quick_model = pipeline._personal_human_delay(
        LONG, received_at=now - timedelta(seconds=5), now=now
    )
    assert quick_model == round(3 + len(LONG) / 5 - 5)
    slow_model = pipeline._personal_human_delay(
        LONG, received_at=now - timedelta(seconds=120), now=now
    )
    assert slow_model == round(len(LONG) / 5 * 0.6)  # still ~23 s of "typing..."
    assert (
        pipeline._personal_human_delay(SHORT, received_at=now - timedelta(seconds=60), now=now) == 2
    )


@override_settings(**FIXED)
def test_stranger_floor_still_holds():
    now = timezone.now()
    assert pipeline._personal_human_delay("Dạ", received_at=now, now=now, is_stranger=True) == 5


@override_settings(ZALO_PERSONAL_TYPING_PULSE_SECONDS=4)
def test_typing_shows_for_the_whole_wait():
    assert pipeline.typing_plan(SHORT, 5) == [0, 4]
    assert pipeline.typing_plan(LONG, 40) == list(range(0, 40, 4))
    assert pipeline.typing_plan(LONG, 0) == []


def test_heavy_request_detection(llm, inbound):
    message = inbound()
    run = AIReplyLog.objects.create(
        tenant=message.tenant,
        conversation=message.conversation,
        inbound_message=message,
        outcome=AIReplyLog.Outcome.SKIPPED,
    )
    assert pipeline._heavy_request(run, ["model_fast"]) is False
    for reason in ("poem_ok", "video_watched", "web_search", "design_with_photo"):
        assert pipeline._heavy_request(run, [reason]) is True


@override_settings(**FIXED)
def test_personal_send_waits_by_length_and_types_until_sent(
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
    llm.reply(LONG)
    message = inbound()
    with django_capture_on_commit_callbacks(execute=True):
        run = pipeline.process_inbound_message(message.pk)
    assert run.outcome == AIReplyLog.Outcome.RETRY_SCHEDULED
    assert sends and 30 <= sends[0] <= 45
    assert shown == [1]  # "typing..." starts right after the draft
    pulse = settings.ZALO_PERSONAL_TYPING_PULSE_SECONDS
    assert typed and typed[-1] < sends[0] <= typed[-1] + pulse  # ...and lasts until the send
