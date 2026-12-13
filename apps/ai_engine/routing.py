"""Pick the model for one reply (cost plan 13/12/2026, tầng 3 + 4).

Most Zalo turns are short everyday chat ("dạ", "ok anh", "mai mấy giờ?"). They go to the fast
model (Claude Haiku 5.5, thinking off), which costs about 1/20 of the main model per token.
A turn goes to the main model (Claude Sonnet 5.5, effort low) when it needs more:

- photos or videos to look at,
- a poem, a song, a picture/poster, or another long piece of writing,
- money, price, contract or payment topics (they also wait for a person: CLAUDE.md rule 3),
- a customer or partner who is close to buying or asks for a person,
- a long message.

The decision is made in code from the message itself, with no extra model call. Routing only
chooses the model; the prompt, the rules and every check after the reply stay the same.
``AI_MODEL_ROUTING_ENABLED=false`` sends every reply to the main model as before.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from django.conf import settings

from . import media, poetry, safety
from .style import _LONG_ASK

# Folded (no diacritics) words that ask for a song or music.
_SONG_WORDS = ("bai hat", "sang tac", "nhac", "giai dieu", "hop am")
# Folded words for a story, plan or other long piece of work beyond a chat line.
_LONG_WORDS = tuple(safety.fold(w) for w in _LONG_ASK) + (
    "ke hoach",
    "phan tich",
    "so sanh",
    "tu van",
)
_WORD = re.compile(r"\w+")
# Voice notes arrive transcribed to text, so they count as plain chat.
_PLAIN_TYPES = frozenset({"text", "sticker", "audio"})


@dataclass(frozen=True)
class Route:
    kind: str  # "fast" | "main"
    model: str
    effort: str
    max_tokens: int
    thinking: str | None  # "disabled" or None (provider default)
    reason: str


def _folded_words(text: str) -> str:
    return " " + " ".join(_WORD.findall(safety.fold(text or ""))) + " "


def _has_any(folded: str, words: tuple[str, ...]) -> bool:
    return any(f" {w} " in folded for w in words)


def main_route(reason: str) -> Route:
    return Route(
        "main",
        settings.LLM_MODEL_MAIN,
        settings.LLM_EFFORT_REPLY,
        settings.LLM_REPLY_MAX_TOKENS,
        None,
        reason,
    )


def fast_route(reason: str = "simple") -> Route:
    return Route(
        "fast",
        settings.LLM_MODEL_FAST,
        settings.LLM_EFFORT_FAST,
        settings.LLM_FAST_REPLY_MAX_TOKENS,
        "disabled" if settings.LLM_FAST_REPLY_THINKING_OFF else None,
        reason,
    )


def needs_main(text: str, *, relationship: str, has_media: bool) -> str:
    """Why this turn needs the main model, or "" when the fast model is enough."""
    if has_media:
        return "media"
    if len(text) > settings.AI_ROUTING_MAX_SIMPLE_CHARS:
        return "long_message"
    folded = _folded_words(text)
    if poetry.requested_form(text) or " tho " in folded:
        return "poem"
    if _has_any(folded, _SONG_WORDS):
        return "song"
    if media.asks_design(text):
        return "design"
    if _has_any(folded, _LONG_WORDS):
        return "long_ask"
    if safety.sensitive_topics(text):
        return "sensitive"
    if relationship in ("customer", "partner") and (
        safety.hot_lead_keyword(text) or safety.asks_for_human(text)
    ):
        return "lead"
    return ""


def pick(conversation, prompt, pending: list, videos: list) -> Route:
    """The route for the reply to ``pending`` (the contact's messages since the last reply)."""
    if not settings.AI_MODEL_ROUTING_ENABLED:
        return main_route("routing_off")
    text = "\n".join(m.content or "" for m in pending)
    has_media = (
        bool(videos)
        or any(m.images for m in prompt.messages)
        or any(m.message_type not in _PLAIN_TYPES for m in pending)
    )
    reason = needs_main(
        text, relationship=conversation.contact.relationship_type, has_media=has_media
    )
    return main_route(reason) if reason else fast_route()
