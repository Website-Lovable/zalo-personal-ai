"""Song flow: lyrics + chords go out as the reply text; a recording follows when possible.

1. ``parse_request`` reads the ``song`` block of the reply JSON (only when make_audio).
2. ``record_request`` (pipeline, auto-reply runs only) stores it as a ``Song``: pending,
   blocked (forbidden style/content) or over_limit (daily caps). Drafts that wait for the
   owner never get a recording.
3. ``after_text_sent`` (right after the lyrics went out) queues ``make_and_send`` on Celery,
   so a slow music service never delays the text.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from common.audit import log_action

from .generator import MusicError, get_music_service
from .models import Song
from .rules import AVAILABLE, UNAVAILABLE, blocked_reason

logger = logging.getLogger(__name__)
COUNTED = (Song.Status.PENDING, Song.Status.SENT)
_CHORD = re.compile(r"\[[A-G][^\]\s]{0,8}\]")


def _clean_line(line) -> str:
    # The sung lines must not carry chords like "[Am]" (the service would sing them).
    return " ".join(_CHORD.sub("", str(line)).split())


def parse_request(llm_text: str) -> dict:
    """{"title", "style", "sections"} when the model wants a recording, else {}."""
    try:
        data = json.loads(llm_text)
    except (TypeError, ValueError):
        return {}
    block = data.get("song") if isinstance(data, dict) else None
    if not isinstance(block, dict) or block.get("make_audio") is not True:
        return {}
    sections = []
    for section in block.get("sections") or []:
        if not isinstance(section, dict):
            continue
        lines = [_clean_line(x) for x in section.get("lines") or []]
        lines = [x for x in lines if x]
        if lines:
            name = " ".join(str(section.get("name") or "").split())[:100]
            sections.append({"name": name or f"Part {len(sections) + 1}", "lines": lines})
    if not sections:
        return {}
    return {
        "title": " ".join(str(block.get("title") or "").split())[:120],
        "style": " ".join(str(block.get("style") or "").split())[:300],
        "sections": sections,
    }


def enabled_for(conversation) -> bool:
    """A recording can be sent here: feature on, a service configured, personal Zalo."""
    from apps.ai_engine import skills

    return (
        bool(settings.AI_MUSIC_ENABLED)
        and get_music_service() is not None
        and conversation.channel.is_personal
        and skills.allowed(conversation.tenant_id, skills.MUSIC)
    )


def remaining_today(conversation, now=None) -> int:
    """Recordings still allowed today for this conversation: min(tenant left, contact left)."""
    local = timezone.localtime(now or timezone.now())
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    today = Song.objects.for_tenant(conversation.tenant).filter(
        created_at__gte=start, created_at__lt=start + timedelta(days=1), status__in=COUNTED
    )
    tenant_left = settings.AI_MUSIC_DAILY_LIMIT_PER_TENANT - today.count()
    contact_left = (
        settings.AI_MUSIC_DAILY_LIMIT_PER_CONTACT
        - today.filter(conversation__contact=conversation.contact).count()
    )
    return max(0, min(tenant_left, contact_left))


def availability_note(conversation, now=None) -> str:
    """Line for the volatile prompt. Lyrics and chords are always possible."""
    if enabled_for(conversation) and remaining_today(conversation, now) > 0:
        return AVAILABLE
    return UNAVAILABLE


def record_request(run, conversation, request: dict) -> Song | None:
    if not request or not enabled_for(conversation):
        return None
    lyrics = "\n".join(line for s in request["sections"] for line in s["lines"])
    status, error = Song.Status.PENDING, ""
    reason = blocked_reason(request["style"], request["title"], lyrics)
    if reason:
        status, error = Song.Status.BLOCKED, f"blocked:{reason}"
    elif remaining_today(conversation) <= 0:
        status, error = Song.Status.OVER_LIMIT, "daily limit"
    song = Song.objects.create(
        tenant=conversation.tenant,
        conversation=conversation,
        reply_log=run,
        status=status,
        error=error,
        lyrics=lyrics,
        seconds=settings.AI_MUSIC_SECONDS,
        data_origin=conversation.data_origin,
        **request,
    )
    if status != Song.Status.PENDING:
        log_action("music.song_refused", obj=song, changes={"status": status, "error": error})
    else:
        from apps.ai_engine import skills

        skills.record_use(conversation.tenant_id, skills.MUSIC)
    return song


def after_text_sent(run) -> bool:
    """Queue the recording of ``run`` (if any) now that its lyrics were sent."""
    song = Song.objects.filter(reply_log=run, status=Song.Status.PENDING).first()
    if song is None:
        return False
    from .tasks import make_and_send_song

    transaction.on_commit(lambda: make_and_send_song.delay(song.pk))
    return True


def make_and_send(song_id: int) -> Song | None:
    """Record the song and send the mp3 to the contact (Celery). Never raises."""
    from apps.conversations.models import Message
    from apps.permissions import checker

    song = (
        Song.objects.select_related("tenant", "conversation__channel", "conversation__contact")
        .filter(pk=song_id, status=Song.Status.PENDING)
        .first()
    )
    if song is None:
        return None
    conversation = song.conversation
    late = checker.skip_reason(conversation)  # emergency stop / takeover meanwhile
    if late:
        return _done(song, Song.Status.DROPPED, f"late:{late}")
    service = get_music_service()
    if service is None:
        return _done(song, Song.Status.DROPPED, "no music service")
    try:  # the personal Zalo package is optional and isolated (CLAUDE.md rule 2)
        from apps.channels.providers.personal_unofficial import control
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            get_adapter,
        )
    except ImportError:  # pragma: no cover - Phase 2b not installed
        return _done(song, Song.Status.FAILED, "no personal adapter")
    try:
        recording = service.record(song.style, song.sections, song.seconds)
    except MusicError as exc:
        logger.warning("song %s could not be recorded: %s", song.pk, exc)
        return _done(song, Song.Status.FAILED, f"service:{exc}")
    except Exception as exc:  # noqa: BLE001 - a broken song must not break anything else
        logger.exception("song %s could not be recorded", song.pk)
        return _done(song, Song.Status.FAILED, f"service:{exc.__class__.__name__}")
    song.provider, song.model = recording.provider, recording.model
    if recording.audio and len(recording.audio) <= settings.MUSIC_LIBRARY_MAX_BYTES:
        song.audio = recording.audio  # kept for the dashboard library
    try:
        message_id = get_adapter().send_file(
            conversation.channel,
            conversation.contact.zalo_user_id,
            recording.audio,
            _filename(song.title),
        )
    except RestrictionDetected as exc:  # same safety stop as a text send (CLAUDE.md rule 2)
        control.handle_restriction(conversation.channel, exc)
        return _done(song, Song.Status.FAILED, f"restriction:{exc.kind}")
    except Exception as exc:  # noqa: BLE001 - a song never breaks the conversation
        logger.warning("song %s send failed: %s", song.pk, exc.__class__.__name__)
        message_id = ""
    if not message_id:
        return _done(song, Song.Status.FAILED, "send failed")
    message, _ = Message.objects.get_or_create(
        idempotency_key=f"zalo:{conversation.channel_id}:outbound:{message_id}"[:255],
        defaults={
            "tenant": conversation.tenant,
            "conversation": conversation,
            "direction": Message.Direction.OUTBOUND,
            "content": f"[Bài hát AI sáng tác] {song.title or 'Bài hát'}",
            "message_type": Message.MessageType.AUDIO,
            "is_ai_generated": True,
            "zalo_message_id": message_id[:100],
            "zalo_timestamp": timezone.now(),
            "data_origin": conversation.data_origin,
        },
    )
    song.output_message = message
    return _done(song, Song.Status.SENT)


def _filename(title: str) -> str:
    """ASCII file name for Zalo, e.g. "mung-sinh-nhat-me.mp3"."""
    from apps.ai_engine.safety import fold

    slug = re.sub(r"[^a-z0-9]+", "-", fold(title or "")).strip("-")[:60]
    return f"{slug or 'bai-hat'}.mp3"


def _done(song: Song, status: str, error: str = "") -> Song:
    song.status, song.error = status, (error or "")[:300]
    song.save()
    log_action(
        f"music.song_{status}",
        obj=song,
        changes={"title": song.title, "provider": song.provider, "error": song.error},
    )
    return song
