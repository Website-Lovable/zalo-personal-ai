"""Speech to text: turn a contact's voice message (or a video's sound) into Vietnamese text.

Backend: Groq-hosted Whisper large-v3 (``STT_BACKEND=groq``, key in ``GROQ_API_KEY``), about
$0.111 per hour of audio. ``mock`` returns a fixed text for tests and demos; ``off`` disables.

Shared entry point, also used by the video thread: ``transcribe(audio, media_type)`` returns
the text, or ``None`` when speech to text is off, has no key, the audio is too big, the
service fails, or the result is a known Whisper "silence" hallucination. Callers must treat
``None`` as "could not hear it" and never guess.

For voice messages, ``transcribe_pending`` fills ``Message.content`` with the transcript (so the
inbox, the safety checks and the model all see what was said) and marks
``attachment["stt"]`` as ``ok``/``failed`` so each message is sent to the service once.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import urlsplit

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
MOCK_TRANSCRIPT = "(bản chép thử tin thoại)"

# Whisper invents these on silence or noise, especially in Vietnamese (YouTube outros).
_HALLUCINATIONS = (
    "ghiền mì gõ",
    "subscribe",
    "đăng ký kênh",
    "like và đăng ký",
    "cảm ơn các bạn đã theo dõi",
    "cảm ơn các bạn đã xem",
    "hẹn gặp lại các bạn trong",
    "vietsub",
    "amara.org",
)

# File name extension Groq should see, by content type (it sniffs the format by name).
_EXTENSIONS = {
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
    "audio/m4a": "m4a",
    "audio/aac": "m4a",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/ogg": "ogg",
    "audio/opus": "ogg",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/webm": "webm",
    "audio/flac": "flac",
    "video/mp4": "mp4",
}
_KNOWN_EXT = {"m4a", "mp3", "mp4", "mpeg", "mpga", "ogg", "opus", "wav", "webm", "flac", "aac"}
_URL_RE = re.compile(r"https?://\S+")


def enabled() -> bool:
    backend = settings.STT_BACKEND
    if not settings.STT_ENABLED or backend == "off":
        return False
    if backend == "groq":
        return bool(settings.GROQ_API_KEY)
    return backend == "mock"


def is_hallucination(text: str) -> bool:
    low = text.lower()
    return any(h in low for h in _HALLUCINATIONS)


def _filename(media_type: str, url: str = "") -> str:
    ext = urlsplit(url).path.rsplit(".", 1)[-1].lower() if "." in urlsplit(url).path else ""
    if ext == "aac":
        ext = "m4a"
    if ext not in _KNOWN_EXT:
        ext = _EXTENSIONS.get(media_type.split(";")[0].strip().lower(), "m4a")
    return f"voice.{ext}"


def transcribe(audio: bytes, media_type: str, *, filename: str = "") -> str | None:
    """Vietnamese text of ``audio``, or ``None`` (off, no key, too big, failed, silence)."""
    if not audio or not enabled():
        return None
    if len(audio) > settings.STT_MAX_BYTES:
        logger.info("stt: audio over %s bytes", settings.STT_MAX_BYTES)
        return None
    if settings.STT_BACKEND == "mock":
        return MOCK_TRANSCRIPT
    try:
        response = httpx.post(
            GROQ_URL,
            headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
            data={
                "model": settings.STT_MODEL,
                "language": settings.STT_LANGUAGE,
                "response_format": "json",
                "temperature": "0",
            },
            files={"file": (filename or _filename(media_type), audio, media_type or None)},
            timeout=settings.STT_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as exc:
        logger.warning("stt: request failed: %s", exc.__class__.__name__)
        return None
    if response.status_code != 200:
        logger.warning("stt: HTTP %s", response.status_code)
        return None
    try:
        text = str(response.json().get("text") or "").strip()
    except ValueError:
        return None
    if not text or is_hallucination(text):
        logger.info("stt: empty or silence transcript")
        return None
    return text[: settings.STT_MAX_CHARS]


def fetch_audio(url: str) -> tuple[bytes, str] | None:
    """Download a voice file from a Zalo media host (same allowlist as photos)."""
    from .media import allowed_url

    if not allowed_url(url):
        logger.info("stt: host not allowed: %s", urlsplit(url or "").hostname)
        return None
    limit = settings.STT_MAX_BYTES
    try:
        with httpx.Client(timeout=15, follow_redirects=False) as client:
            with client.stream("GET", url) as response:
                if response.status_code != 200:
                    logger.info("stt: download HTTP %s", response.status_code)
                    return None
                media_type = response.headers.get("content-type", "").split(";")[0].strip()
                if media_type.startswith(("image/", "text/")):
                    logger.info("stt: not audio (%s)", media_type)
                    return None
                body = b""
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > limit:
                        logger.info("stt: voice over %s bytes", limit)
                        return None
    except httpx.HTTPError as exc:
        logger.info("stt: download failed: %s", exc.__class__.__name__)
        return None
    return (body, media_type) if body else None


def _voice_url(message) -> str:
    attachment = message.attachment or {}
    if attachment.get("href"):
        return str(attachment["href"])
    found = _URL_RE.search(message.content or "")  # OA/Bot put the link in the text
    return found.group(0) if found else ""


def transcribe_message(message) -> str | None:
    """Transcribe one audio message once; store the text in ``content``. Returns it."""
    from apps.conversations.models import Message

    if message.message_type != Message.MessageType.AUDIO or not enabled():
        return None
    attachment = dict(message.attachment or {})
    if attachment.get("stt"):
        return message.content if attachment["stt"] == "ok" else None
    url = _voice_url(message)
    text = None
    if url:
        fetched = fetch_audio(url)
        if fetched is not None:
            body, media_type = fetched
            text = transcribe(body, media_type, filename=_filename(media_type, url))
    attachment["stt"] = "ok" if text else "failed"
    message.attachment = attachment
    fields = ["attachment"]
    if text:
        # Keep a caption if there was one; drop a bare link (OA/Bot) the model cannot use.
        caption = _URL_RE.sub("", message.content or "").strip()
        caption = re.sub(r"^\[[^\]]*\]\s*", "", caption).strip()
        message.content = f"{caption}\n{text}".strip() if caption else text
        fields.append("content")
    Message.objects.filter(pk=message.pk).update(**{f: getattr(message, f) for f in fields})
    return text


def transcribe_pending(conversation) -> int:
    """Transcribe the contact's voice messages after the last reply. Returns how many."""
    from apps.conversations.models import Message

    from . import skills

    if not enabled():
        return 0
    left = skills.remaining(conversation.tenant_id, skills.VOICE)
    cap = settings.STT_MAX_PER_REPLY if left is None else min(left, settings.STT_MAX_PER_REPLY)
    if cap <= 0:
        return 0
    last_out = (
        Message.objects.filter(conversation=conversation, direction=Message.Direction.OUTBOUND)
        .order_by("-id")
        .values_list("id", flat=True)
        .first()
    )
    voices = Message.objects.filter(
        conversation=conversation,
        direction=Message.Direction.INBOUND,
        message_type=Message.MessageType.AUDIO,
    )
    if last_out is not None:
        voices = voices.filter(id__gt=last_out)
    done = 0
    for message in voices.order_by("id")[:cap]:
        if transcribe_message(message):
            done += 1
    skills.record_use(conversation.tenant_id, skills.VOICE, done)
    return done
