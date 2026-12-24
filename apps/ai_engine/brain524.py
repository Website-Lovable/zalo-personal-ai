"""Bộ não Zalo Bot V5.25, loaded in layers (mục 15.1 of the document).

The layered loader arrived with V5.24, which is why the module, its guards and the setting
still say 524; the document it loads is always the newest one.

``brain_v525.txt`` is Phần 0-18 of the owner's document, verbatim (the appendices are for
people and never reach the model). Nothing here sends the whole file: every turn carries the
core (Phần 0, table 1.5, the bans, pronouns and writing rules) and only the parts this contact
and this turn need.

Which tenants use it is set by ``AI_BRAIN_V524_TENANT_IDS``. The document is written for one
owner's business, so it is never switched on for everyone at once.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from django.conf import settings

from .safety import fold

BRAIN_VERSION = "V5.25"
_FILE = Path(__file__).with_name("brain_v525.txt")

_BAR = re.compile(r"^={10,}$", re.M)
_PART_HEADING = re.compile(r"^PHẦN (\d+)\. .+$", re.M)
_SECTION_HEADING = re.compile(r"^(\d+\.\d+) .+$", re.M)

CORE = ("0", "1.5", "5", "7.1", "7.2", "7.4", "7.5", "7.6", "7.7", "12", "13")
#: Contact group -> parts that stay the same for every turn with that group.
GROUP_PARTS = {
    "customer": ("9", "10"),
    "family": ("4", "16.1"),
    "unknown": ("4", "16.1"),
}


def enabled(tenant) -> bool:
    return tenant is not None and tenant.pk in settings.AI_BRAIN_V524_TENANT_IDS


@lru_cache(maxsize=1)
def _document() -> dict[str, str]:
    """{"9": whole Phần 9, "9.1": section 9.1, ...} with the ruled lines removed."""
    text = _FILE.read_text(encoding="utf-8")
    text = _BAR.sub("", text)
    found: dict[str, str] = {}
    headings = list(_PART_HEADING.finditer(text))
    for index, match in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = re.sub(r"\n{3,}", "\n\n", text[match.start() : end]).strip()
        found[match.group(1)] = body
        sections = list(_SECTION_HEADING.finditer(body))
        for at, section in enumerate(sections):
            stop = sections[at + 1].start() if at + 1 < len(sections) else len(body)
            found[section.group(1)] = body[section.start() : stop].strip()
    return found


def parts(*keys: str) -> str:
    document = _document()
    return "\n\n".join(document[k] for k in keys)


def core() -> str:
    return parts(*CORE)


def group_parts(group: str, *, website: bool = False) -> str:
    keys = GROUP_PARTS[group] + (("16.3",) if website else ())
    return parts(*keys)


# ---------------------------------------------------------------------------------------------
# Signals read from the contact's own words. Folded = lowercase without diacritics.
# ---------------------------------------------------------------------------------------------
_BUSY = (
    "dang lai xe",
    "dang chay xe",
    "dang tren duong",
    "dang di duong",
    "dang hop",
    "co cuoc goi",
    "co dien thoai",
    "nghe dien thoai",
    "on qua",
    "dang ban",
    "ban roi",
    "noi sau",
    "nhan lai sau",
    "lat nua",
    "ti nua",
    "buon ngu",
    "di ngu",
)
# Accented phrases match accented text only ("buồn" is not "buôn bán").
_UPSET = (
    "làm ăn kiểu gì",
    "bực",
    "tức quá",
    "thất vọng",
    "phàn nàn",
    "khiếu nại",
    "hôm qua không ai trả lời",
    "không ai trả lời tôi",
    "không ai trả lời anh",
    "không ai trả lời chị",
    "sao hỏi nhiều",
    "lừa đảo",
    "tệ quá",
)
_FEELING = (
    "mệt",
    "chán",
    "oải",
    "buồn",
    "lo quá",
    "sợ",
    "ngại",
    "không rành",
    "học không nổi",
    "nghe nhiều rồi",
    "quảng cáo",
    "có thật không",
    "không tin",
    "hay quá",
    "vui quá",
    "gấp",
)
_SHORT_REPLIES = ("u", "uh", "um", "ok", "oke", "vang", "da")


def _plain(text: str) -> str:
    return " " + " ".join(re.findall(r"\w+", fold(text))) + " "


def _any_folded(text: str, phrases) -> bool:
    plain = _plain(text)
    return any(f" {p} " in plain for p in phrases)


def _any_accented(text: str, phrases) -> bool:
    lowered = text.lower()
    return any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", lowered) for p in phrases)


def upset(latest: str) -> bool:
    return _any_accented(latest, _UPSET)


def busy(latest: str) -> bool:
    return _any_folded(latest, _BUSY)


def emotional(latest: str, inbound: list[str]) -> bool:
    """A feeling to read, or three clipped answers in a row (bored or busy)."""
    short = [_plain(t).strip() for t in inbound[-3:]]
    clipped = len(short) == 3 and all(s in _SHORT_REPLIES for s in short)
    return clipped or _any_accented(latest, _UPSET + _FEELING)


_ABBREVIATION = re.compile(
    r"(?<![\w])(?:a|c|e|ac|k|ko|kg|hok|dc|đc|đx|chx|j|z|ntn|bn|bh|ns|vs|cx|trc|ng|nv|kh|hđ|tv|bg|"
    r"kd|cty|sđt|trl|ms|hnay|hqua|đt|sp|dth)(?![\w])",
    re.I,
)


def has_abbreviations(text: str) -> bool:
    return bool(_ABBREVIATION.search(text))


# First cell of each row of Phần 18 (folded prefix) -> words that show the contact's trade.
_TRADES = (
    ("ban hang, cham khach", ("ban hang", "kinh doanh", "sale", "doi kd", "cham soc khach")),
    ("marketing", ("marketing", "noi dung", "content", "dang bai")),
    ("ke toan", ("ke toan", "chung tu", "doi chieu")),
    ("nhan su", ("nhan su", "tuyen dung", "ho so ung vien")),
    ("hanh chinh", ("hanh chinh", "thu ky", "cong van", "bien ban")),
    ("giao vien", ("giao vien", "giang vien", "cham bai", "soan bai", "day van", "day hoc")),
    ("chu doanh nghiep", ("chu doanh nghiep", "chu shop", "nhan vien hoi", "giam doc")),
    (
        "kho, san xuat",
        ("san xuat", "xuong", "quan ly kho", "thu kho", "kho hang", "nhap kho", "giao ca"),
    ),
    ("cua hang", ("cua hang", "ban online", "ban tren mang", "shop")),
    ("bat dong san", ("bat dong san", "bao hiem")),
    ("spa", ("spa", "phong kham", "nha khoa", "tham my")),
    ("co quan", ("co quan", "nha nuoc", "truong hoc", "so ban nganh")),
)


def trade_line(inbound: list[str]) -> str:
    """The one row of Phần 18 that fits what the contact said about their work ('' if none)."""
    plain = _plain(" \n ".join(inbound))
    for prefix, words in _TRADES:
        if not any(f" {w} " in plain for w in words):
            continue
        for row in _document()["18"].splitlines():
            if "|" in row and fold(row).startswith(prefix):
                # V5.25 9.4: the tip column is for the specialist, never for the model.
                name, scene = (cell.strip() for cell in row.split("|")[:2])
                return (
                    f"Nghề khách (Phần 18): {name}. Cảnh hay gặp: {scene}. Dùng để gọi đúng "
                    "cảnh, không bày cách làm."
                )
    return ""


def samples(group: str, latest: str, inbound: list[str], *, returning: bool = False) -> list[str]:
    """Section numbers of the two Phần 17 conversations closest to this turn (at most 2)."""
    if group == "family":
        return ["17.8", "17.9"]
    said = " \n ".join(inbound)
    picks: list[str] = []
    if _any_accented(latest, _UPSET):
        picks.append("17.7")
    if busy(latest):
        picks.append("17.3")
    if returning:
        picks.append("17.10")
    if _any_folded(latest, ("nguoi hay may", "bot a", "phai bot", "may tra loi")):
        picks.append("17.12")
    if _any_folded(latest, ("khong cho so", "khong de so", "khong de lai so", "so bi goi")):
        picks.append("17.13")
    if _any_accented(latest, ("giá", "bn tiền", "bao nhiêu tiền", "học phí", "chi phí")):
        picks.append("17.6")
    if _any_folded(latest, ("viet ho", "viet giup", "soan giup", "sua giup", "lam ho")):
        picks.append("17.11")
    if _any_folded(said, ("giao vien", "day van", "gan 50", "lon tuoi", "gia roi")):
        picks.append("17.4")
    if _any_folded(said, ("spa", "quang cao", "nghe nhieu roi")):
        picks.append("17.5")
    if group == "customer":
        picks.append("17.2")
    return list(dict.fromkeys(picks))[:2]


def turn_parts(
    group: str, latest: str, inbound: list[str], *, has_media: bool, returning: bool = False
) -> str:
    """The layers only this turn needs: situation, skills, abbreviations, trade, samples."""
    keys: list[str] = []
    if busy(latest):
        keys.append("11")
    if emotional(latest, inbound):
        keys.append("8")
    if has_media or _any_folded(
        latest, ("viet ho", "viet giup", "soan", "tinh giup", "tra giup", "tim giup", "tho")
    ):
        keys.append("14")
    if has_abbreviations(latest):
        keys.append("6")
    if returning:
        keys.append("3.3")
    blocks = [parts(*keys)] if keys else []
    if group == "customer":
        trade = trade_line(inbound)
        if trade:
            blocks.append(trade)
    chosen = samples(group, latest, inbound, returning=returning)
    if chosen:
        blocks.append(
            "Cuộc trò chuyện mẫu gần tình huống này. Học cách đi, không chép câu, không mang "
            "tên hay chi tiết trong mẫu sang khách này.\n\n" + parts(*chosen)
        )
    return "\n\n".join(blocks)
