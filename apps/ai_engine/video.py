"""Watch a video a contact sent: a few frames plus what is said in it, for the model.

Steps: download the video (only from Zalo's media hosts, at most ``AI_VIDEO_MAX_BYTES``),
read its length with ffprobe, take ``AI_VIDEO_FRAMES`` evenly spaced frames with ffmpeg
(longest side at most ``AI_VIDEO_FRAME_WIDTH`` px), and, when the video has sound and speech-to-text
is available (``apps.ai_engine.speech.transcribe``), turn its first
``AI_VIDEO_AUDIO_MAX_SECONDS`` into text.

Anything that fails returns what was gathered so far (possibly nothing); the caller then
falls back to the thumbnail, and with nothing at all to the old "thả tim" (❤️).
"""

from __future__ import annotations

import base64
import logging
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from django.conf import settings

from .llm import LLMImage
from .media import allowed_url, fetch_image

logger = logging.getLogger(__name__)

_VIDEO_TYPES = ("video/", "application/octet-stream", "binary/octet-stream")


@dataclass
class VideoView:
    """What the assistant got out of one video."""

    frames: list[LLMImage] = field(default_factory=list)
    transcript: str = ""
    duration: float | None = None
    from_thumbnail: bool = False  # only the cover picture could be loaded
    has_audio: bool = False

    @property
    def seen(self) -> bool:
        return bool(self.frames or self.transcript)


def _run(args: list[str], timeout: int) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(args, capture_output=True, timeout=timeout, check=False)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.info("video: %s failed: %s", args[0], exc.__class__.__name__)
        return None


def download(url: str, dest: Path) -> bool:
    if not allowed_url(url):
        logger.info("video: host not allowed: %s", urlsplit(url or "").hostname)
        return False
    limit = settings.AI_VIDEO_MAX_BYTES
    size = 0
    try:
        with httpx.Client(timeout=20, follow_redirects=False) as client:
            with client.stream("GET", url) as response:
                if response.status_code != 200:
                    logger.info("video: HTTP %s", response.status_code)
                    return False
                media_type = response.headers.get("content-type", "").split(";")[0].strip()
                if media_type and not media_type.startswith(_VIDEO_TYPES):
                    logger.info("video: not a video (%s)", media_type)
                    return False
                with dest.open("wb") as out:
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > limit:
                            logger.info("video: over %s bytes", limit)
                            return False
                        out.write(chunk)
    except (httpx.HTTPError, OSError) as exc:
        logger.info("video: download failed: %s", exc.__class__.__name__)
        return False
    return size > 0


def probe(path: Path) -> tuple[float | None, bool]:
    """(duration in seconds, has an audio stream)."""
    done = _run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
            "-of", "default=noprint_wrappers=1", str(path),
        ],
        timeout=20,
    )  # fmt: skip
    if done is None or done.returncode != 0:
        return None, False
    duration, audio = None, False
    for line in done.stdout.decode("utf-8", "replace").splitlines():
        key, _, value = line.partition("=")
        if key == "duration":
            try:
                duration = float(value)
            except ValueError:
                pass
        elif key == "codec_type" and value == "audio":
            audio = True
    return duration, audio


def frame_times(duration: float | None, count: int) -> list[float]:
    """Evenly spaced moments, away from the very first/last frame (often black)."""
    if count <= 0:
        return []
    if not duration or duration <= 0:
        return [0.0]
    return [round(duration * (i + 0.5) / count, 2) for i in range(count)]


def _scale(size: int) -> str:
    """Longest side at most ``size`` px (phone videos are portrait), keep the aspect ratio."""
    return f"scale='if(gte(iw,ih),min({size},iw),-2)':'if(gte(iw,ih),-2,min({size},ih))'"


def extract_frames(path: Path, workdir: Path, duration: float | None) -> list[LLMImage]:
    width = settings.AI_VIDEO_FRAME_WIDTH
    frames = []
    for i, at in enumerate(frame_times(duration, settings.AI_VIDEO_FRAMES)):
        out = workdir / f"f{i}.jpg"
        done = _run(
            [
                "ffmpeg", "-nostdin", "-v", "error", "-ss", str(at), "-i", str(path),
                "-frames:v", "1", "-vf", _scale(width), "-q:v", "5", "-y",
                str(out),
            ],
            timeout=30,
        )  # fmt: skip
        if done is None or done.returncode != 0 or not out.exists() or not out.stat().st_size:
            continue
        frames.append(LLMImage("image/jpeg", base64.b64encode(out.read_bytes()).decode("ascii")))
    return frames


def _transcriber():
    try:
        from .speech import transcribe  # built in the voice-message work
    except ImportError:
        return None
    return transcribe


def extract_speech(path: Path, workdir: Path) -> str:
    transcribe = _transcriber()
    if transcribe is None:
        return ""
    out = workdir / "audio.ogg"
    done = _run(
        [
            "ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1",
            "-ar", "16000", "-t", str(settings.AI_VIDEO_AUDIO_MAX_SECONDS),
            "-c:a", "libopus", "-b:a", "24k", "-y", str(out),
        ],
        timeout=90,
    )  # fmt: skip
    if done is None or done.returncode != 0 or not out.exists() or not out.stat().st_size:
        return ""
    try:
        text = transcribe(out.read_bytes(), "audio/ogg")
    except Exception:  # noqa: BLE001 - a failed transcript must not stop the reply
        logger.exception("video: transcription failed")
        return ""
    return " ".join(str(text or "").split())[: settings.AI_VIDEO_TRANSCRIPT_MAX_CHARS]


def ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def watch(attachment: dict | None) -> VideoView:
    """Look at one video. Never raises; an empty view means nothing could be seen."""
    attachment = attachment or {}
    view = VideoView()
    href = attachment.get("href") or ""
    if settings.AI_VIDEO_ENABLED and href and ffmpeg_available():
        try:
            with tempfile.TemporaryDirectory(prefix="zalo-video-") as tmp:
                workdir = Path(tmp)
                source = workdir / "video"
                if download(href, source):
                    view.duration, view.has_audio = probe(source)
                    view.frames = extract_frames(source, workdir, view.duration)
                    if view.has_audio:
                        view.transcript = extract_speech(source, workdir)
        except Exception:  # noqa: BLE001 - never break the reply over a video
            logger.exception("video: watching failed")
    if not view.frames and settings.AI_VIDEO_ENABLED and settings.AI_VISION_ENABLED:
        thumb = attachment.get("thumb")
        image = fetch_image(thumb) if thumb else None
        if image is not None:
            view.frames = [image]
            view.from_thumbnail = True
    return view
