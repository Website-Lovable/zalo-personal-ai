"""Bộ não V5.0 Phần 6.5, points 1-4: the code, not the model, checks a reply's format.

* ``clean`` removes what Zalo shows badly: markdown marks (**, __, backticks, # headings),
  the long dash (—, –) and system labels such as [Ảnh] (Phần 6.2).
* ``faults`` counts words (max 90), visible lines (max 5) and questions (max 1, at the end)
  (Phần 6.1.3-6.1.4).
* ``polish`` cleans every reply and, when a normal chat reply still breaks a limit, asks the
  model once to rewrite it; the rewrite is used only when it has fewer faults. Poems, songs
  and replies to an explicit request for a list, story or explanation may be longer (6.1.1).
"""

from __future__ import annotations

import json
import logging
import re

from django.conf import settings

from .llm import LLMError, LLMMessage

logger = logging.getLogger(__name__)

MAX_WORDS = 90
MAX_LINES = 5
MAX_QUESTIONS = 1

_BOLD = re.compile(r"\*\*|__|`+")
_HEADING = re.compile(r"(?m)^[ \t]*#{1,6}[ \t]+")
_RANGE = re.compile(r"(\d)\s*[—–]\s*(\d)")
_DASH = re.compile(r"[ \t]*[—–][ \t]*")
_LABEL = re.compile(r"\[(?:Khác|Ảnh|Video|Note|Âm thanh|File|Sticker|Vị trí)\][ \t]*", re.I)
_URL = re.compile(r"https?://\S+|www\.\S+", re.I)
_WORD = re.compile(r"\w", re.UNICODE)

# The contact asked for something longer than a chat line (Phần 6.1.1, 6.2.3).
_LONG_ASK = (
    "thơ",
    "bài hát",
    "lời bài",
    "truyện",
    "kể chuyện",
    "giải thích",
    "liệt kê",
    "hướng dẫn",
    "chi tiết",
    "từng bước",
    "bài tập",
    "dịch giúp",
    "dịch sang",
    "viết giúp",
    "soạn giúp",
    "caption",
)

_FIX_SCHEMA = {
    "type": "object",
    "properties": {"reply": {"type": "string"}},
    "required": ["reply"],
    "additionalProperties": False,
}


def clean(text: str) -> str:
    """Strip markdown marks, long dashes and system labels; keep everything else."""
    if not text:
        return text
    out = _BOLD.sub("", text)
    out = _HEADING.sub("", out)
    out = _RANGE.sub(r"\1 đến \2", out)
    out = _DASH.sub(", ", out)
    out = _LABEL.sub("", out)
    out = re.sub(r",\s*,", ",", out)
    out = re.sub(r"(?m)^,\s*", "", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return "\n".join(line.rstrip() for line in out.split("\n")).strip()


def faults(text: str) -> list[str]:
    """Which hard limits of Phần 6.1.3/6.1.4 the reply breaks ([] = fine)."""
    found = []
    words = [w for w in text.split() if _WORD.search(w)]
    if len(words) > MAX_WORDS:
        found.append(f"{len(words)} từ (tối đa {MAX_WORDS})")
    lines = [line for line in text.split("\n") if line.strip()]
    if len(lines) > MAX_LINES:
        found.append(f"{len(lines)} dòng (tối đa {MAX_LINES})")
    plain = _URL.sub("", text)
    questions = plain.count("?")
    if questions > MAX_QUESTIONS:
        found.append(f"{questions} câu hỏi (tối đa {MAX_QUESTIONS})")
    if questions and _WORD.search(plain[plain.rindex("?") + 1 :]):
        found.append("câu hỏi không nằm ở cuối tin")
    return found


def _long_content(result_text: str, request: str) -> bool:
    try:
        data = json.loads(result_text)
    except (TypeError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    poem = data.get("poem") or {}
    song = data.get("song") or {}
    if (isinstance(poem, dict) and poem.get("lines")) or (
        isinstance(song, dict) and song.get("sections")
    ):
        return True
    asked = (request or "").lower()
    return any(word in asked for word in _LONG_ASK)


def polish(reply: str, result_text: str, request: str, provider, tenant) -> tuple[str, list[str]]:
    """Clean the reply and hold a normal chat reply to the V5.0 limits (one rewrite at most)."""
    if not settings.AI_FORMAT_CHECK_ENABLED or not (reply or "").strip():
        return reply, []
    cleaned = clean(reply)
    reasons = ["format_cleaned"] if cleaned != reply.strip() else []
    if _long_content(result_text, request):
        return cleaned, reasons
    found = faults(cleaned)
    if not found:
        return cleaned, reasons
    ask = (
        "Tin nhắn Zalo dưới đây vi phạm quy tắc định dạng: "
        + "; ".join(found)
        + ".\n\nTin nhắn:\n"
        + cleaned
        + "\n\nHãy viết lại cho đúng: tối đa 5 dòng và 90 từ, tối đa 1 câu hỏi và đặt ở cuối "
        "tin, không markdown, không gạch đầu dòng, không dấu gạch dài. Giữ nguyên ý chính, "
        "xưng hô, tên riêng và mọi con số; không thêm thông tin mới."
    )
    # A short rewrite is simple work: fast model, thinking off (cost plan 13/12/2026) — but
    # that's a platform (Claude) cost tier, meaningless to a tenant's own BYOK provider (its
    # one configured model_name, not a Claude name, would be overridden and always fail;
    # 28/12/2026 bug found after deploy, see zalo-byok-llm-design).
    fast_model = (
        settings.LLM_MODEL_FAST
        if getattr(provider, "key_source", "platform") == "platform"
        else None
    )
    try:
        fixed = provider.generate(
            [LLMMessage("user", ask)],
            system="Bạn biên tập tin nhắn Zalo tiếng Việt cho ngắn gọn, tự nhiên.",
            max_tokens=800,
            model=fast_model,
            json_schema=_FIX_SCHEMA,
            effort=settings.LLM_EFFORT_FAST,
            thinking="disabled" if settings.LLM_FAST_REPLY_THINKING_OFF else None,
        )
    except LLMError as exc:
        logger.info("format fix failed: %s", exc)
        return cleaned, [*reasons, "format_faults"]
    from .llm import record_usage

    record_usage(
        tenant,
        fixed,
        purpose="format_check",
        key_source=getattr(provider, "key_source", "platform"),
    )
    try:
        new = json.loads(fixed.text).get("reply") or ""
    except (TypeError, ValueError, AttributeError):
        new = ""
    new = clean(str(new))
    if not new or len(faults(new)) >= len(found):
        return cleaned, [*reasons, "format_faults"]
    return new, [*reasons, "format_fixed"]
