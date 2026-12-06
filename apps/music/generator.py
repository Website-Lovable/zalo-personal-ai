"""Music services that turn written lyrics into a recorded song (mp3).

``ElevenLabsMusic`` uses the official Eleven Music API (``POST /v1/music`` with a composition
plan: our own sections and lines are sung as written; tracks are cleared for commercial use on
paid plans). Chosen 06/12/2026: official API, lyrics in any language, ~0.15 USD per minute.
No key = no recording; the contact still gets the lyrics and chords as text.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx
from django.conf import settings

ELEVENLABS_URL = "https://api.elevenlabs.io/v1/music"
MAX_SECTIONS = 8
MAX_LINES = 30  # per section (API limit)
MAX_LINE_CHARS = 200  # per line (API limit)


class MusicError(Exception):
    pass


@dataclass
class Recording:
    audio: bytes  # mp3
    provider: str
    model: str


def split_seconds(sections: list[dict], total: int) -> list[int]:
    """Share ``total`` seconds over the sections by their number of lines (3 s minimum)."""
    weights = [max(1, len(s.get("lines") or [])) for s in sections]
    whole = sum(weights)
    return [max(3, round(total * w / whole)) for w in weights]


def composition_plan(style: str, sections: list[dict], total_seconds: int) -> dict:
    sections = sections[:MAX_SECTIONS]
    durations = split_seconds(sections, total_seconds)
    return {
        "positive_global_styles": [s.strip() for s in style.split(",") if s.strip()][:10]
        or ["gentle acoustic ballad"],
        "negative_global_styles": ["explicit", "distorted", "harsh noise"],
        "sections": [
            {
                "section_name": (str(section.get("name") or f"Part {i + 1}"))[:100],
                "positive_local_styles": [],
                "negative_local_styles": [],
                "duration_ms": min(120_000, seconds * 1000),
                "lines": [str(x)[:MAX_LINE_CHARS] for x in section.get("lines") or []][:MAX_LINES],
            }
            for i, (section, seconds) in enumerate(zip(sections, durations, strict=True))
        ],
    }


class ElevenLabsMusic:
    provider = "elevenlabs"

    def __init__(self, api_key: str, model: str, timeout: float):
        self.api_key, self.model, self.timeout = api_key, model, timeout

    def record(self, style: str, sections: list[dict], seconds: int) -> Recording:
        try:
            response = httpx.post(
                ELEVENLABS_URL,
                params={"output_format": "mp3_44100_128"},
                headers={"xi-api-key": self.api_key, "Content-Type": "application/json"},
                json={
                    "model_id": self.model,
                    "composition_plan": composition_plan(style, sections, seconds),
                },
                timeout=self.timeout,
            )
        except httpx.HTTPError as exc:
            raise MusicError(f"network:{exc.__class__.__name__}") from exc
        if response.status_code != 200:
            # 422 bad_composition_plan = the service refused the style (copyrighted, etc.).
            raise MusicError(f"http {response.status_code}: {response.text[:200]}")
        if not response.content:
            raise MusicError("empty audio")
        return Recording(response.content, self.provider, self.model)


class MockMusic:
    """Tests and demo machines: a tiny silent mp3 frame, no network."""

    provider = "mock"
    model = "mock"

    def record(self, style: str, sections: list[dict], seconds: int) -> Recording:
        return Recording(b"\xff\xfb\x90\x64" + b"\x00" * 413, self.provider, self.model)


def get_music_service():
    """The configured service, or None when recorded songs are off (no key)."""
    backend = settings.AI_MUSIC_BACKEND
    if backend == "mock":
        return MockMusic()
    if backend == "elevenlabs" and settings.ELEVENLABS_API_KEY:
        return ElevenLabsMusic(
            settings.ELEVENLABS_API_KEY,
            settings.AI_MUSIC_MODEL,
            settings.AI_MUSIC_TIMEOUT_SECONDS,
        )
    return None
