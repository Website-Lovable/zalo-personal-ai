"""Input masking and output safety checks (Kickoff 4, Blueprint B4 step [8]).

- ``mask_sensitive``: remove ID/bank/card numbers and similar from text before it goes into
  an LLM prompt.
- ``sensitive_topics``: price / contract / money topics. Any hit forces ``need_approval``
  (Kickoff 3 #4, CLAUDE.md rule 3) whatever the permission rules say.
- ``check_output``: post-LLM filter. Flags make an auto reply a draft for a human.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# 9+ digits, optionally grouped with spaces/dots/dashes: CCCD (12), CMND (9), bank accounts,
# card numbers, phone numbers. They never need to reach the model verbatim.
_LONG_NUMBER = re.compile(r"(?<![\w])(?:\d[ .\-]?){8,}\d(?![\w])")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_SECRET_HINT = re.compile(
    r"(?i)\b(otp|mã xác (?:nhận|thực)|mật khẩu|password|pin)\b\s*[:là]*\s*\S+",
)


def mask_sensitive(text: str) -> str:
    if not text:
        return text
    text = _SECRET_HINT.sub(lambda m: m.group(1) + " [đã ẩn]", text)
    text = _EMAIL.sub("[email đã ẩn]", text)
    return _LONG_NUMBER.sub("[số đã ẩn]", text)


def fold(text: str) -> str:
    """Public alias: lowercase, no Vietnamese diacritics."""
    return _fold(text)


def _fold(text: str) -> str:
    """Lowercase and strip Vietnamese diacritics so 'Giá', 'gia', 'GIÁ' all match."""
    text = unicodedata.normalize("NFD", text.lower()).replace("đ", "d")
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


# Topic code -> phrases. A phrase with Vietnamese diacritics ("giá") only matches accented
# text, so "gia đình" is not a price question; an ASCII phrase ("bao gia") also matches the
# text with diacritics removed, because people often type without accents.
SENSITIVE_TOPICS: dict[str, tuple[str, ...]] = {
    "gia": (
        "giá",
        "bao gia",
        "bang gia",
        "gia ca",
        "gia bao nhieu",
        "bao nhieu tien",
        "het bao nhieu",
        "price",
        "pricing",
        "quote",
    ),
    # Negotiating the final price: always the owner's call, whatever the handoff style.
    "gia_chot": (
        "chiet khau",
        "giam gia",
        "bot gia",
        "chot gia",
        "gia chot",
        "gia cuoi",
        "khuyen mai",
        "uu dai",
        "discount",
    ),
    "hop_dong": ("hop dong", "ky ket", "dieu khoan", "contract", "cam ket"),
    "tien": (
        "tiền",
        "thanh toan",
        "chuyen khoan",
        "hoa don",
        "cong no",
        "hoan tien",
        "dat coc",
        "tam ung",
        "stk",
        "so tai khoan",
        "payment",
        "invoice",
        "refund",
    ),
}

# Lead nóng (Quy chế Zalo AI v3 #6): khách dùng từ này -> báo chủ ngay, không chờ duyệt xong.
HOT_LEAD_PHRASES: tuple[str, ...] = (
    "gap",
    "can ngay",
    "muon dat",
    "dat hang",
    "chot don",
    "mua luon",
    "lam ngay",
    "trieu khai ngay",
)


def hot_lead_keyword(text: str) -> str | None:
    """First hot-lead phrase found in ``text``, or ``None``."""
    for phrase in HOT_LEAD_PHRASES:
        if _has(text or "", phrase):
            return phrase
    return None


# Contact asks for a person: always hand over (escalate).
HANDOFF_PHRASES: tuple[str, ...] = (
    "gap nguoi that",
    "noi chuyen voi nguoi",
    "gap truc tiep",
    "nhan vien tu van",
    "goi cho toi",
    "goi cho em",
    "goi lai cho",
    "human",
    "real person",
)

_AI_SELF_DISCLOSURE = (
    "la mot ai",
    "la tri tue nhan tao",
    "mo hinh ngon ngu",
    "language model",
    "as an ai",
    "toi la ai",
    "claude",
    "anthropic",
)
_PROMISE_WORDS = ("cam ket", "dam bao", "chac chan", "bao hanh", "mien phi")
_URL = re.compile(r"https?://|www\.", re.I)
# Bộ não V5.24 12.1: any form of a price. Wider than _MONEY: ranges ("5-7 triệu"), "1tr2",
# "$20", "500/người" and amounts written in words ("vài triệu").
_PRICE = re.compile(
    r"(?i)(?:(?<![\w])(?:\$|usd\s?)\s?\d[\d.,]*"
    r"|(?:\d[\d.,]*\s*(?:-|–|—|~|đến|tới)\s*)?\d[\d.,]*\s*"
    r"(?:k|nghìn|ngàn|tr|triệu|trieu|tỷ|tỉ|ty|đồng|đ|vnd|vnđ|usd|\$)\d*(?![a-zà-ỹ])"
    r"|\d[\d.,]*\s*/\s*(?:người|buổi|khóa|khoá|tháng)(?![a-zà-ỹ])"
    r"|(?<![\w])(?:một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười|chục|trăm|vài|mấy)"
    r"(?:\s+(?:mươi|trăm|chục))?\s+(?:triệu|tỷ|tỉ|nghìn|ngàn)(?![a-zà-ỹ]))"
)
_PRICE_TALK = ("giá", "bao gia", "hoc phi", "chi phi", "bn tien", "bao nhieu tien", "gia bn")


def mask_prices(text: str) -> str:
    return _PRICE.sub("[giá: không nêu]", text or "")


def about_price(text: str) -> bool:
    return any(_has(text or "", w) for w in _PRICE_TALK)


_MONEY = re.compile(r"(?i)\d[\d.,]*\s*(?:k|nghìn|ngàn|tr|triệu|tỷ|ty|đ|vnd|vnđ|usd|\$)(?![a-zà-ỹ])")


def _contains(haystack: str, phrase: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(phrase)}(?![\w])", haystack) is not None


def _has(text: str, phrase: str) -> bool:
    lowered = unicodedata.normalize("NFC", text.lower())
    if phrase.isascii():
        return _contains(_fold(text), phrase)
    return _contains(lowered, unicodedata.normalize("NFC", phrase.lower()))


def sensitive_topics(text: str, extra_topics: list[str] | None = None) -> list[str]:
    """Topic codes found in ``text``. ``extra_topics`` = owner's topics_to_avoid."""
    text = text or ""
    hits = [code for code, words in SENSITIVE_TOPICS.items() if any(_has(text, w) for w in words)]
    for topic in extra_topics or []:
        topic = str(topic or "").strip()
        if topic and (_has(text, topic) or _contains(_fold(text), _fold(topic))):
            hits.append(f"avoid:{_fold(topic)[:40]}")
    return hits


# Topics the "natural" handoff style (Quy chế v3) lets the AI answer itself: asking for a
# price range. The reply may only state amounts found in the owner's own profile.
PRICE_RANGE_TOPICS = frozenset({"gia"})


def _amount_key(match: str) -> str:
    return re.sub(r"[\s.,]", "", _fold(match))


def unknown_amounts(text: str, known_text: str) -> list[str]:
    """Money amounts in ``text`` that do not appear in ``known_text`` (the owner profile)."""
    from .calc import money_values  # calc imports this module

    known = {_amount_key(m.group(0)) for m in _MONEY.finditer(known_text or "")}
    values = money_values(known_text or "")  # "1tr2" in the profile = "1.200.000đ" in a reply
    return [
        m.group(0)
        for m in _MONEY.finditer(text or "")
        if _amount_key(m.group(0)) not in known and not (money_values(m.group(0)) & values)
    ]


def asks_for_human(text: str) -> bool:
    return any(_has(text or "", p) for p in HANDOFF_PHRASES)


def _squash(text: str) -> str:
    return " ".join(re.sub(r"[-–—:,.!?()\"']+", " ", _fold(text)).split())


def _ai_meta(text: str, own_names: list[str]) -> bool:
    """AI self-talk in a reply, ignoring the assistant's own configured name."""
    folded = _squash(text)
    for name in own_names:
        name = _squash(str(name or ""))
        if name:
            folded = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", folded)
    return any(_contains(folded, w) for w in _AI_SELF_DISCLOSURE)


@dataclass
class OutputCheck:
    text: str
    flags: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.flags


def check_output(
    text: str,
    *,
    max_chars: int,
    extra_topics: list[str] | None = None,
    price_range_from: str | None = None,
    own_names: list[str] | None = None,
    no_prices: bool = False,
    asked_price: bool = False,
):
    """Clean the model's reply and list the reasons a human must look at it first.

    ``own_names``: the assistant's configured name ("AI - Trợ lý Thầy Sơn") on a channel where
    the AI openly speaks as an assistant. Introducing itself by that name ("Tôi là AI - Trợ lý
    Thầy Sơn") is not an AI self-disclosure leak; other AI talk still is.

    ``no_prices`` (bộ não V5.24): a reply about price that carries any amount is held,
    wherever the amount came from. ``asked_price``: the contact's messages ask about price.

    ``price_range_from``: owner profile text. When given (natural handoff style), a reply that
    talks about price is fine as long as every amount in it comes from that text."""
    cleaned = (text or "").strip().strip('"').strip()
    flags: list[str] = []
    if not cleaned:
        return OutputCheck("", ["empty"])
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rsplit(" ", 1)[0] + "…"
        flags.append("too_long")
    topics = sensitive_topics(cleaned, extra_topics)
    if price_range_from is not None:
        topics = [t for t in topics if t not in PRICE_RANGE_TOPICS]
        if unknown_amounts(cleaned, price_range_from):
            flags.append("money_amount")
    elif _MONEY.search(cleaned):
        flags.append("money_amount")
    flags += [f"sensitive:{code}" for code in topics]
    if no_prices and (asked_price or about_price(cleaned)) and _PRICE.search(cleaned):
        flags.append("price_number")
    if any(_has(cleaned, w) for w in _PROMISE_WORDS):
        flags.append("promise")
    if _URL.search(cleaned):
        flags.append("link")
    if _LONG_NUMBER.search(cleaned) or _EMAIL.search(cleaned):
        flags.append("personal_data")
    if _ai_meta(cleaned, own_names or []):
        flags.append("ai_meta")
    return OutputCheck(cleaned, sorted(set(flags)))
