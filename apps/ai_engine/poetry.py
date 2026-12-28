"""Poems in the reply: the rules the model follows and a code check of the form.

Models often miscount Vietnamese syllables or miss the rhyme of lục bát / thất ngôn. The reply
JSON carries ``poem`` = {form, lines}; :func:`check` counts syllables, level tones (thanh bằng)
and rhymes in code, and :func:`polish` asks the model once to fix a poem that breaks its form,
keeping the fixed version only if it has fewer faults (owner's request 06/12/2026: "giỏi làm
thơ ... như người thật").
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata

from django.conf import settings

from . import safety
from .llm import LLMError, LLMMessage

logger = logging.getLogger(__name__)

FORMS = (
    "none",
    "luc_bat",
    "song_that_luc_bat",
    "that_ngon_tu_tuyet",
    "that_ngon_bat_cu",
    "ngu_ngon",
    "ngu_ngon_duong_luat",
    "tu_do",
    "other",
)
FORM_NAMES = {
    "luc_bat": "lục bát",
    "song_that_luc_bat": "song thất lục bát",
    "that_ngon_tu_tuyet": "thất ngôn tứ tuyệt",
    "that_ngon_bat_cu": "thất ngôn bát cú Đường luật",
    "ngu_ngon": "ngũ ngôn (thơ 5 chữ)",
    "ngu_ngon_duong_luat": "ngũ ngôn Đường luật",
}
POEM_SCHEMA = {
    "type": "object",
    "properties": {
        "form": {"type": "string", "enum": list(FORMS)},
        "lines": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["form", "lines"],
    "additionalProperties": False,
}

POETRY_RULES = [
    "Poems: when asked for a poem without a form, write lục bát of 4 to 6 lines (the "
    "owner's Thơ 68 AI way), longer only if they ask. Count the syllables of every line "
    "before answering (one written word = one syllable).",
    "Lục bát: a 6-syllable line then an 8-syllable line, repeated, ending on an 8-syllable "
    "line. The 6th syllable of the 6-line rhymes with the 6th syllable of the 8-line after "
    "it, and the 8th syllable of the 8-line rhymes with the 6th syllable of the next 6-line; "
    "those rhyming syllables take a level tone (thanh bằng: no mark or dấu huyền), and "
    "syllables 2-4-6 go bằng-trắc-bằng. Song thất lục bát: 7-7-6-8 syllables per stanza.",
    "Thất ngôn tứ tuyệt = 4 lines of 7 syllables, thất ngôn bát cú = 8 lines of 7: the last "
    "syllables of lines 1, 2, 4 (6, 8) share one level-tone rhyme (vần bằng); in bát cú "
    "lines 3-4 and 5-6 are parallel couplets (đối). Ngũ ngôn = 5 syllables per line, the "
    "even lines rhyme.",
    "Đường luật (thất ngôn bát cú, thất ngôn tứ tuyệt, ngũ ngôn Đường luật; 'thơ Đường "
    "luật' with no more detail = thất ngôn bát cú): the tone of syllable 2 of line 1 sets "
    "luật bằng or luật trắc; in every line syllables 2-4-6 alternate (nhị tứ lục phân "
    "minh; 2-4 in ngũ ngôn), syllables 1-3-5 are free; niêm: lines 1-8, 2-3, 4-5, 6-7 "
    "share the tone of syllable 2, while the two lines of each couplet oppose it; one "
    "level-tone rhyme for the whole poem. Bát cú follows đề (1-2), thực (3-4), luận (5-6), "
    "kết (7-8); thực and luận are parallel in words and meaning (đối).",
    "Fit the occasion of the poem: birthday, mừng thọ, 8/3, 20/10, 20/11, Tết, wedding, "
    "graduation, a new baby, get well, condolences. Celebrations are bright and warm; "
    "condolences are calm and respectful, with no emoji and no jokes.",
    "Inside the poem keep the chat's pronouns for this relationship (mẹ-con, bố-con, "
    "anh-em, vợ-chồng, ông bà-cháu, thầy-trò) and weave in real details from the history "
    "(their name, the occasion, something they did); invent no facts about them.",
    "Thơ 68 AI: first take from the request the occasion, the recipient's name, the "
    "relationship, what they did or are like, the wish and who sends it; ask one short "
    "question only when a detail the poem depends on is missing (whom it is for, the "
    "occasion). Never assume the sender is the recipient's student, junior or relative, "
    "and never credit a title, age or achievement nobody gave. Each poem has one real "
    "detail about the person or occasion and a clear wish; never force a rhyme with a "
    "clumsy word or a job title, check meaning and flow, not only counts. Asked for several "
    "versions, write independent poems on different traits, never repeating a line or "
    "swapping only the name.",
    "Thơ chữ đầu / thơ tên: when asked to hide a name in the poem, start the lines with the "
    "words (or letters) of that name in order.",
    "Write an original poem and never pass off a famous poem as yours; if they ask for a "
    "known poem, name its author and quote only lines you are sure of.",
    "Field 'poem': when the reply contains a poem, set poem.form to its form and poem.lines "
    "to its verse lines exactly as they appear in the reply (no title, no greeting); "
    "otherwise form 'none' and no lines. Code checks syllables and rhymes and may ask you to "
    "fix the poem.",
]

# Words in the request that name a form (folded: no diacritics, lowercase).
_REQUESTED = (
    ("song that", "song_that_luc_bat"),
    ("luc bat", "luc_bat"),
    ("bat cu", "that_ngon_bat_cu"),
    ("tu tuyet", "that_ngon_tu_tuyet"),
    ("that ngon", "that_ngon"),
    ("7 chu", "that_ngon"),
    ("bay chu", "that_ngon"),
    ("ngu ngon", "ngu_ngon"),
    ("5 chu", "ngu_ngon"),
    ("nam chu", "ngu_ngon"),
)

_TONE_MARKS = {"\u0301", "\u0300", "\u0309", "\u0303", "\u0323"}  # sắc huyền hỏi ngã nặng
_TRAC_MARKS = _TONE_MARKS - {"\u0300"}
_ONSETS = sorted(
    "ngh ng nh ch gh gi kh ph th tr qu b c d đ g h k l m n p r s t v x".split(),
    key=len,
    reverse=True,
)
_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def requested_form(text: str) -> str:
    """The form the contact named ("làm bài thơ lục bát"), or "" when none."""
    folded = safety.fold(text or "")
    if "tho" not in folded and "luc bat" not in folded and "duong luat" not in folded:
        return ""
    if "duong luat" in folded:
        if any(w in folded for w in ("ngu ngon", "5 chu", "nam chu")):
            return "ngu_ngon_duong_luat"
        if "tu tuyet" in folded:
            return "that_ngon_tu_tuyet"
        return "that_ngon_bat_cu"
    for words, form in _REQUESTED:
        if words in folded:
            return form
    return ""


def syllables(line: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFC", line or ""))


def is_level(syllable: str) -> bool:
    """Thanh bằng: no tone mark (ngang) or dấu huyền."""
    marks = set(unicodedata.normalize("NFD", syllable.lower()))
    return not (marks & _TRAC_MARKS)


_VOWELS = set("aăâeêioôơuưy")
# Near rhymes poets accept (thông vận: 'nhau' / 'dâu' in Truyện Kiều): same ending, close vowel.
_LOOSE = str.maketrans({"ă": "a", "â": "a", "ô": "o", "ơ": "o", "ê": "e"})


def rhyme(syllable: str) -> str:
    """The rhyme part (vần) without tone or onset: 'thương' -> 'ương', 'gì' -> 'i'."""
    text = unicodedata.normalize("NFD", syllable.lower())
    text = unicodedata.normalize("NFC", "".join(c for c in text if c not in _TONE_MARKS))
    for onset in _ONSETS:
        if text.startswith(onset) and len(text) > len(onset):
            rest = text[len(onset) :]
            if onset == "gi" and rest[0] not in _VOWELS:
                rest = "i" + rest  # 'gìn' -> 'in'
            text = rest
            break
    if len(text) > 1 and text[0] == "o" and text[1] in "aăe":
        text = text[1:]  # glide: 'hoa' rhymes with 'ca'
    elif len(text) > 1 and text[0] == "u" and text[1] in "yêâ":
        text = text[1:]  # 'tuyết' -> 'yết'
    if text.startswith("yê"):
        text = "i" + text[1:]
    if text == "y":
        text = "i"
    return text


def _rhymes(a: str, b: str) -> bool:
    return rhyme(a).translate(_LOOSE) == rhyme(b).translate(_LOOSE)


def _count_faults(lines: list[list[str]], sizes: list[int]) -> list[str]:
    faults = []
    for i, (words, size) in enumerate(zip(lines, sizes, strict=False), start=1):
        if len(words) != size:
            faults.append(f"dòng {i} có {len(words)} chữ, cần {size} chữ")
    return faults


def _luc_bat(lines: list[list[str]], stanza: tuple[int, ...] = (6, 8)) -> list[str]:
    sizes = [stanza[i % len(stanza)] for i in range(len(lines))]
    faults = _count_faults(lines, sizes)
    if len(lines) % len(stanza) or len(lines) < 2:
        faults.append(f"bài phải kết thúc bằng câu 8 chữ (bộ {'-'.join(map(str, stanza))})")
    if faults:
        return faults
    for i, words in enumerate(lines):
        n = i + 1
        if sizes[i] == 6:
            if not is_level(words[5]):
                faults.append(f"chữ thứ 6 dòng {n} ('{words[5]}') phải là thanh bằng")
            if i + 1 < len(lines) and sizes[i + 1] == 8 and not _rhymes(words[5], lines[i + 1][5]):
                faults.append(
                    f"chữ thứ 6 dòng {n} ('{words[5]}') phải vần với chữ thứ 6 dòng {n + 1} "
                    f"('{lines[i + 1][5]}')"
                )
        elif sizes[i] == 8:
            for pos in (5, 7):
                if not is_level(words[pos]):
                    faults.append(f"chữ thứ {pos + 1} dòng {n} ('{words[pos]}') phải là thanh bằng")
            nxt = i + 1
            if nxt < len(lines) and sizes[nxt] == 6 and not _rhymes(words[7], lines[nxt][5]):
                faults.append(
                    f"chữ cuối dòng {n} ('{words[7]}') phải vần với chữ thứ 6 dòng {n + 1} "
                    f"('{lines[nxt][5]}')"
                )
    return faults


def _duong_tones(lines: list[list[str]], positions: tuple[int, ...]) -> list[str]:
    """Nhị tứ lục phân minh inside each line, then niêm/đối of syllable 2 between lines."""
    faults = []
    for n, words in enumerate(lines, start=1):
        tones = [is_level(words[p - 1]) for p in positions]
        if any(tones[i] == tones[i + 1] for i in range(len(tones) - 1)):
            shown = ", ".join(f"'{words[p - 1]}'" for p in positions)
            faults.append(
                f"dòng {n}: các chữ thứ {'-'.join(map(str, positions))} ({shown}) phải đổi "
                "thanh bằng/trắc xen kẽ (nhị tứ lục phân minh)"
            )
    first = is_level(lines[0][1])
    for n, words in enumerate(lines, start=1):
        # Couplets oppose, neighbouring couplets stick (niêm): X, ¬X, ¬X, X, X, ¬X, ¬X, X.
        expected = first if n % 4 in (0, 1) else not first
        if n > 1 and is_level(words[1]) != expected:
            tone = "bằng" if expected else "trắc"
            faults.append(
                f"chữ thứ 2 dòng {n} ('{words[1]}') phải là thanh {tone} (niêm, đối với "
                "các dòng khác)"
            )
    return faults


def _that_ngon(lines: list[list[str]], form: str, size: int = 7) -> list[str]:
    count = {"that_ngon_tu_tuyet": 4, "that_ngon_bat_cu": 8}.get(form)
    faults = []
    if count and len(lines) != count:
        faults.append(f"bài {FORM_NAMES[form]} phải có đúng {count} câu, đang có {len(lines)}")
    if count is None and len(lines) not in (4, 8):
        faults.append(f"thơ Đường luật cần 4 hoặc 8 câu, đang có {len(lines)}")
    faults += _count_faults(lines, [size] * len(lines))
    if faults:
        return faults
    ends = [words[-1] for words in lines]
    rhyme_lines = [n for n in (2, 4, 6, 8) if n <= len(lines)]
    base = ends[1]
    if not is_level(base):
        faults.append(f"chữ cuối dòng 2 ('{base}') phải là thanh bằng (vần bằng)")
    for n in rhyme_lines[1:]:
        if not _rhymes(ends[n - 1], base) or not is_level(ends[n - 1]):
            faults.append(f"chữ cuối dòng {n} ('{ends[n - 1]}') phải vần bằng với '{base}'")
    if is_level(ends[0]) and not _rhymes(ends[0], base):
        faults.append(f"chữ cuối dòng 1 ('{ends[0]}') phải vần với '{base}' (hoặc là thanh trắc)")
    return faults + _duong_tones(lines, (2, 4, 6) if size == 7 else (2, 4))


def check(form: str, lines: list[str]) -> list[str]:
    """Faults of a poem against its form, in Vietnamese (empty = fine or not checked)."""
    words = [syllables(line) for line in lines if syllables(line)]
    if not words or any(any(ch.isdigit() for ch in "".join(w)) for w in words):
        return []  # nothing to check, or numbers whose spoken syllables we cannot count
    if form == "luc_bat":
        return _luc_bat(words)
    if form == "song_that_luc_bat":
        return _luc_bat(words, (7, 7, 6, 8))
    if form in ("that_ngon", "that_ngon_tu_tuyet", "that_ngon_bat_cu"):
        return _that_ngon(words, form)
    if form == "ngu_ngon_duong_luat":
        return _that_ngon(words, form, size=5)
    if form == "ngu_ngon":
        return _count_faults(words, [5] * len(words))
    return []


def _parse(text: str) -> dict:
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def poem_of(result_text: str) -> tuple[str, list[str]]:
    """(form, verse lines) the model declared in the reply JSON."""
    poem = _parse(result_text).get("poem")
    if not isinstance(poem, dict):
        return "none", []
    form = str(poem.get("form") or "none")
    lines = [" ".join(str(x).split()) for x in (poem.get("lines") or []) if str(x).strip()]
    return (form if form in FORMS else "other"), lines[:60]


def _span(reply_lines: list[str], verse: list[str]) -> tuple[int, int] | None:
    """Where the verse lines sit in the reply (first, last index), or None if not found."""
    clean = [" ".join(line.split()) for line in reply_lines]
    try:
        first = clean.index(verse[0])
        last = len(clean) - 1 - clean[::-1].index(verse[-1])
    except ValueError:
        return None
    return (first, last) if first <= last else None


_FIX_SCHEMA = {
    "type": "object",
    "properties": {"lines": {"type": "array", "items": {"type": "string"}}},
    "required": ["lines"],
    "additionalProperties": False,
}


def polish(reply: str, result_text: str, request: str, provider, tenant) -> tuple[str, list[str]]:
    """Check the poem in ``reply`` and, when it breaks its form, ask the model once to fix it.

    Returns (reply, reasons) where reasons notes what happened for the reply log. Any problem
    (no poem, lines not found, model error) keeps the reply as it is.
    """
    if not settings.AI_POEM_CHECK_ENABLED:
        return reply, []
    form, verse = poem_of(result_text)
    wanted = requested_form(request)
    if wanted and not (wanted == "that_ngon" and form.startswith("that_ngon")):
        form = wanted  # they asked for lục bát etc.: hold the poem to that form
    if not verse or (form not in FORM_NAMES and form != "that_ngon"):
        return reply, []
    reply_lines = reply.split("\n")
    span = _span(reply_lines, verse)
    if span is None:
        return reply, ["poem_unchecked"]
    faults = check(form, verse)
    if not faults:
        return reply, ["poem_ok"]
    name = FORM_NAMES.get(form, "thất ngôn")
    ask = (
        f"Bài thơ {name} dưới đây chưa đúng luật:\n- "
        + "\n- ".join(faults[:12])
        + "\n\nBài thơ:\n"
        + "\n".join(verse)
        + "\n\nHãy viết lại bài thơ cho đúng thể "
        + name
        + ": đúng số chữ mỗi dòng, đúng vần và thanh bằng ở chữ gieo vần. Giữ nguyên ý, "
        "giọng, xưng hô và các tên riêng. Chỉ trả về các dòng thơ, mỗi dòng một phần tử."
    )
    try:
        fixed = provider.generate(
            [LLMMessage("user", ask)],
            system=(
                "Bạn là nhà thơ Việt Nam, thuộc luật thơ lục bát, song thất lục bát, Đường "
                "luật. Đếm kỹ từng chữ trước khi trả lời."
            ),
            max_tokens=2000,
            json_schema=_FIX_SCHEMA,
            effort=settings.LLM_EFFORT_REPLY,
        )
    except LLMError as exc:
        logger.info("poem fix failed: %s", exc)
        return reply, ["poem_faults"]
    from .llm import record_usage

    record_usage(
        tenant, fixed, purpose="poem_check", key_source=getattr(provider, "key_source", "platform")
    )
    new = [" ".join(str(x).split()) for x in (_parse(fixed.text).get("lines") or [])]
    new = [line for line in new if line]
    if not new or len(check(form, new)) >= len(faults):
        return reply, ["poem_faults"]
    first, last = span
    return "\n".join(reply_lines[:first] + new + reply_lines[last + 1 :]), ["poem_fixed"]
