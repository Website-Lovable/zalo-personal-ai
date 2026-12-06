"""What the model is told about writing songs, and the hard checks on a recording request.

The prompt rule is part of the shared brain (docs/BO_NAO_ZALO_AI.md, section "Sáng tác
nhạc"). Whether a recorded song is possible *today* is a per-conversation fact, so it goes in
the volatile prompt (``services.availability_note``); the rule stays in the cached prompt.
"""

from __future__ import annotations

import re

from apps.ai_engine.safety import fold

AVAILABLE = "Recorded song: available today"
UNAVAILABLE = "Recorded song: not available today (lyrics and chords only)"

MUSIC_RULE = (
    "\nSongwriting (field 'song'): when the contact asks for a song (for a birthday, a "
    "wedding, Tết, 8/3, 20/10, 20/11, a parent, a child, a lover, a class, a thank-you, a "
    "lullaby, a cheer-up song...), write a NEW Vietnamese song for that person and occasion "
    "in the reply text: a title line, a style line ('Điệu: ballad nhẹ, nhịp 4/4, ~72 BPM, "
    "giọng Đô trưởng'), then [Verse 1] of 4 lines, [Chorus] of 4 lines with a short hook that "
    "names the occasion or the person, an optional [Verse 2] of 4 lines and '(Lặp lại điệp "
    "khúc)'. Put simple guitar chords in square brackets right before the word where they "
    "change ('[C]Mẹ ơi con [Am]nhớ dáng mẹ [F]hiền'), using a beginner key (C, G or Am) and "
    "3-4 chords. Vietnamese is tonal, so make it singable: parallel lines keep the same "
    "syllable count (6-8 words), line ends rhyme in pairs, and level-tone words (no mark or "
    "huyền) go on held notes and at the end of each line, never sắc/hỏi/ngã/nặng on a long "
    "held note; rising tones (sắc, hỏi, ngã) on rising notes, falling tones (huyền, nặng) "
    "on falling notes; the chorus sits higher than the verse. Use one concrete detail of "
    "the person from the chat, and the right pronouns for the relationship. Keep the whole "
    "reply under 1300 characters; for a longer song ask first. "
    "Never copy the lyrics of an existing song, even partly or when asked; offer a new song "
    "with the same feeling instead. Never name or imitate a real singer, band or composer, "
    "and never write new words for a famous copyrighted melody. No politics, hate, sex, "
    "insults of real people, prices or promises in lyrics. "
    "Fill song: make_audio (true only when the contact wants to HEAR the song, e.g. 'hát "
    "cho mẹ nghe', 'gửi file nhạc', 'thu thành bài hát', and the notes for this conversation "
    f"say '{AVAILABLE}'; if they say '{UNAVAILABLE}', say kindly that you send the lyrics "
    "and chords now and keep make_audio false), title (Vietnamese), style (short ENGLISH "
    "genre, mood, tempo, instruments and voice, e.g. 'gentle Vietnamese acoustic ballad, "
    "warm female vocal, piano and guitar, 72 bpm'; no artist names), sections (name such as "
    "'Verse 1' or 'Chorus' and the sung lines WITHOUT chords, chorus written out again where "
    "it repeats). The reply text says the recording follows, like a person would ('Con thu "
    "bài hát tặng mẹ, mẹ nghe nha'). Not a song request: make_audio false, title '', style "
    "'', sections []."
)

# Folded (no diacritics) phrases that block a recording outright, matched as whole words.
# Artist imitation and covers are refused (copyright, no fakes of real people). Checked on
# the style only: a lyric may say "con muốn làm ca sĩ".
_STYLE_BLOCKED = (
    "style of",
    "in the style",
    "sounds like",
    "sound like",
    "voice of",
    "voice like",
    "cover",
    "remix",
    "karaoke",
    "ca si",
    "giong ca si",
    "giong hat cua",
    "nhac si",
    "ban quyen",
    "loi che",
    "nhac che",
)
# Checked on the style, title and lyrics.
_CONTENT_BLOCKED = (
    "chinh tri",
    "dang cong san",
    "chu tich",
    "thu tuong",
    "tong thong",
    "president",
    "politic",
    "phan dong",
    "nazi",
    "sex",
    "khieu dam",
    "nude",
    "ma tuy",
    "drug",
    "weapon",
    "giet",
    "kill",
)


def _pattern(words) -> re.Pattern:
    return re.compile(r"\b(" + "|".join(re.escape(w) for w in words) + r")\b")


_STYLE = _pattern(_STYLE_BLOCKED + _CONTENT_BLOCKED)
_CONTENT = _pattern(_CONTENT_BLOCKED)


def blocked_reason(style: str, title: str = "", lyrics: str = "") -> str:
    """The first forbidden phrase in the request, or "" when the song may be recorded."""
    match = _STYLE.search(fold(style or "")) or _CONTENT.search(fold(f"{title}\n{lyrics}"))
    return match.group(1) if match else ""
