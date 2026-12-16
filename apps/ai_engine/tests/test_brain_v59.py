"""Bộ não V5.9 (owner 13/12/2026): Zalo online 24/7 and faster replies on personal Zalo.

Measured on SONNGUYEN before the change: the model was ready after ~3 s but the deliberate
wait was 16-56 s for short replies and 2-5 min for replies over 80 characters (86% of them).
"""

from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.test import override_settings
from django.utils import timezone

from apps.ai_engine import brain, pipeline

LONG = (
    "Dạ em cảm ơn anh đã chia sẻ, khóa học bên em có lộ trình rõ ràng cho đội 20 người, em "
    "gửi anh tóm tắt nhé."
)


def test_brain_version_is_v59():
    assert brain.version_at_least("V5.9")
    doc = (Path(settings.BASE_DIR) / "docs" / "BO_NAO_ZALO_AI.md").read_text(encoding="utf-8")
    assert "## Bổ sung V5.9" in doc


def test_v59_ranges_are_seconds_not_minutes():
    assert settings.AI_PERSONAL_REPLY_SINGLE_MIN_SECONDS == 3
    assert settings.AI_PERSONAL_REPLY_SINGLE_MAX_SECONDS == 6
    assert settings.AI_PERSONAL_REPLY_THOUGHT_MIN_SECONDS == 8
    assert settings.AI_PERSONAL_REPLY_THOUGHT_MAX_SECONDS == 15
    assert settings.AI_PERSONAL_REPLY_STRANGER_MIN_SECONDS == 5
    assert settings.ZALO_PERSONAL_MIN_REPLY_DELAY_SECONDS == 2
    # V5.13 replaced these ranges by a wait that follows the reply length (test_brain_v513).


@override_settings(AI_PERSONAL_REPLY_PACE_BY_LENGTH=False)
def test_long_reply_now_waits_at_most_15_seconds_from_the_contact_message():
    assert len(LONG) > settings.AI_PERSONAL_REPLY_THOUGHT_CHAR_THRESHOLD
    now = timezone.now()
    received = now - timedelta(seconds=3)  # debounce + model, as measured
    for _ in range(30):
        wait = pipeline._personal_human_delay(LONG, received_at=received, now=now)
        assert 2 <= wait <= 12  # 8-15 s target minus the 3 s already spent


@override_settings(AI_PERSONAL_REPLY_PACE_BY_LENGTH=False)
def test_short_reply_and_stranger_stay_human_but_quick():
    now = timezone.now()
    for _ in range(30):
        assert 3 <= pipeline._personal_human_delay("Dạ", received_at=now, now=now) <= 6
        stranger = pipeline._personal_human_delay("Dạ", received_at=now, now=now, is_stranger=True)
        assert 5 <= stranger <= 6
    # A slow model never makes it instant: still the 2 s floor (typing shows first).
    late = now - timedelta(seconds=40)
    assert pipeline._personal_human_delay(LONG, received_at=late, now=now) == 2


def test_typing_still_shows_before_a_quick_reply():
    plan = pipeline.typing_plan(LONG, 10)
    assert plan and plan[0] == 0  # typing for the whole 10 s wait
