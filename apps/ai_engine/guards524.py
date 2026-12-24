"""Bộ não V5.24: the rules Haiku does not keep on its own, checked in code.

The first real run (24/12/2026) showed the model knowing these rules and still breaking them:
inviting for a phone number twice, ending every turn with a question, opening every turn with
"Dạ", promising things in the owner's name. Three kinds of help live here:

- ``hints``: one line each, added to the turn's prompt, only when the chat calls for it;
- ``polish``: small edits to the finished reply (drop a repeat invite, a third question in a
  row, a third "Dạ");
- ``needs_owner``: replies that must wait for the owner.

Only used for tenants that run V5.24 (brain524.enabled).
"""

from __future__ import annotations

import re

from . import brain524
from .safety import fold

# "để lại tên", "xin số", "tên và số điện thoại"... (folded, accents removed).
_INVITE = re.compile(
    r"de lai (?:giup em )?(?:ten|so|sdt)(?!\w)"
    r"|(?<!\w)ten (?:va|voi) (?:so|sdt)(?!\w)"
    r"|(?<!\w)xin (?:lai )?(?:so dien thoai|so cua|sdt)(?!\w)"
    r"|(?<!\w)cho (?:em|chau) (?:xin )?so dien thoai(?!\w)"
)
#: A sentence that only explains the invite ("Số chỉ dùng cho việc tư vấn này thôi ạ.").
_NUMBER_USE = re.compile(r"^so (?:cua (?:anh|chi) )?chi dung(?!\w)")
#: The contact brings contact details up again: inviting is fine then.
_CONTACT_TALK = re.compile(r"(?<!\w)(?:goi|lien he|so dien thoai|sdt|dang ky)(?!\w)")
_PHONE = re.compile(r"(?<!\d)0(?:[ .\-]?\d){9}(?!\d)")
#: Words that commit the account owner to doing something (role "as myself").
_OWNER_PROMISE = re.compile(
    r"(?<!\w)(?:sẽ|đang (?:nghĩ cách |tìm cách )?thu xếp(?: để)?)\s+"
    r"(?:về|đến|qua|gửi|chuyển|đón|mua|gọi|lo|thu xếp|ghé|đưa|trả)(?!\w)"
    r"|(?<!\w)(?:về|đến|qua)\s+(?:ngay|liền)(?!\w)"
    r"|(?<!\w)đang (?:nghĩ cách |tìm cách )?thu xếp(?!\w)",
    re.I,
)
_ASKS_IF_BOT = re.compile(r"nguoi hay (?:may|bot|ai)|bot a(?!\w)|phai (?:bot|ai|may) khong")
_INSULT = re.compile(r"(?<!lông )(?<!chân )(?<!\w)mày(?!\w)|(?<!\w)tao(?!\w)", re.I)
_WRITING = re.compile(r"(?<!\w)(?:viet|soan|sua) (?:ho|giup)(?!\w)")
_ACK = re.compile(r"^(?:(?:u|uh|um|uk|ok|oke|okie|vang|da|the a|uh huh)(?: e| em| nhe| a)? ?)+$")
_TRADE_TALK = re.compile(
    r"(?<!\w)(?:nuôi|trồng|làm nghề)\s+(?!(?:con|cháu|bé|chó|mèo)(?!\w))\w+", re.I
)
_PARENT_NAMES = {"me": "mẹ", "ma": "má", "bo": "bố", "ba": "ba"}
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[^\s])")


def _plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", fold(text or "")))


def _invites(text: str) -> bool:
    return bool(_INVITE.search(_plain(text)))


def _ends_asking(text: str) -> bool:
    return re.sub(r"[^\w?.!…]+$", "", text or "").endswith("?")


def _opens_da(text: str) -> bool:
    return bool(re.match(r"\s*[\"“]?Dạ(?!\w)", text or ""))


def _outbound(recent) -> list[str]:
    return [m.content for m in recent if m.direction == "outbound" and (m.content or "").strip()]


def _inbound(recent) -> list[str]:
    return [m.content or "" for m in recent if m.direction == "inbound"]


def _clipped_again(recent, pending) -> bool:
    """A bare "ừ"/"ok" now, and another one just before."""
    said = [_plain(t) for t in _inbound(recent)]
    now = [_plain(m.content) for m in pending]
    if not now or not all(_ACK.match(t) for t in now if t):
        return False
    earlier = said[: len(said) - len(now)]
    return bool(earlier) and bool(_ACK.match(earlier[-1]))


def _invite_blocked(recent, pending) -> bool:
    """Invited already, and the contact has not come back to it."""
    if not any(_invites(t) for t in _outbound(recent)):
        return False
    latest = _plain(" ".join(m.content or "" for m in pending))
    return not _CONTACT_TALK.search(latest)


def hints(
    recent,
    pending,
    *,
    group: str,
    relationship: str = "unknown",
    name: str = "",
    respectful: bool = False,
    as_owner: bool = False,
    returning: bool = False,
) -> list[str]:
    """``respectful``: an elder or family, where "Dạ" stays right."""
    latest = "\n".join(m.content or "" for m in pending)
    out = _outbound(recent)
    lines: list[str] = []
    if relationship == "friend":
        lines.append(
            "Người này là bạn của chủ: xưng hô đúng như các tin trước của bạn trong cuộc này "
            "(ví dụ tôi, ông). Không xưng 'cháu', không mở bằng 'Dạ'; bảng ông, bà gọi cháu "
            "không áp dụng cho bạn bè."
        )
    parent = _PARENT_NAMES.get(_plain(name))
    if parent and relationship == "family":
        lines.append(f"Người nhắn được lưu là '{name}': xưng 'con', gọi '{parent}'.")
    if as_owner:
        lines.append(
            "Bạn đang nhắn như chính chủ: không tự hứa thay chủ (sẽ về, sẽ đến, đang thu xếp, "
            "sẽ gửi, giờ hẹn). Việc đó nói để xem rồi báo lại."
        )
    if _INSULT.search(latest) and group == "customer":
        lines.append(
            "Người này đang nói nặng lời: một câu ghi nhận bình tĩnh, nói đã chuyển chuyên "
            "viên, needs_human true, handoff_reason 'upset'."
        )
    if group != "customer":
        return lines
    if any(_invites(t) for t in out):
        lines.append(
            "Trong cuộc này đã mời để lại tên và số rồi: không mời, không xin lại, trừ khi "
            "khách tự nhắc chuyện liên hệ. Khách đã gõ số thì chỉ hỏi tên nếu còn thiếu."
        )
    if _clipped_again(recent, pending):
        lines.append(
            "Khách chỉ đáp cụt nhiều lần: thôi gợi, không đoán thêm, không hỏi. Một câu ngắn "
            "để cửa mở, hoặc chỉ thả like."
        )
    if out and _ends_asking(out[-1]):
        lines.append("Tin trước đã kết thúc bằng câu hỏi: tin này kết bằng câu kể.")
    if len(out) >= 2 and not respectful and all(_opens_da(t) for t in out[-2:]):
        lines.append("Hai tin trước đã mở bằng 'Dạ': tin này vào thẳng nội dung.")
    if returning:
        lines.append(
            "Khách quay lại: chào, nhắc đúng một chuyện cũ rồi hỏi tới đâu rồi. Chưa nói đã "
            "chuyển hay đã ghi nhận gì."
        )
    if _WRITING.search(_plain(latest)):
        lines.append(
            "Khách nhờ viết: viết ngay bản dùng được trong tin này (để trong ngoặc kép). Tin "
            "nhắn nhắc nợ, email cho khách của họ cũng là việc làm giúp, không phải việc tiền "
            "bạc của bên mình: needs_human false, không hứa ai làm thay họ."
        )
    said = _inbound(recent)
    if brain524.trade_line([m.content or "" for m in pending]):
        lines.append(
            "Khách vừa nói nghề hoặc việc của mình: cho một mẹo dùng được ngay ở dòng nghề "
            "bên trên, nói bằng lời mình."
        )
    elif _TRADE_TALK.search(latest) and not brain524.trade_line(said):
        lines.append(
            "Nghề này không có trong bản đồ nghề: nói thật một câu là em chưa rành nghề này, "
            "mời khách kể một buổi làm có những việc gì. Không tự đoán việc trong nghề."
        )
    return lines


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_END.split(text) if s.strip()]


def _enough(sentences: list[str]) -> bool:
    """Something worth sending is left."""
    return len(_plain(" ".join(sentences)).split()) >= 4


def polish(
    text: str, recent, pending, *, group: str, relationship: str = "unknown", respectful=False
) -> tuple[str, list[str]]:
    """The reply with the third "Dạ", the repeat invite and the third question taken out."""
    reasons: list[str] = []
    text = (text or "").strip()
    if not text:
        return text, reasons
    out = _outbound(recent)
    keep_lines = "\n" in text  # a list or a quoted draft: leave its shape alone
    if group == "customer" and not keep_lines:
        sentences = _sentences(text)
        if _invite_blocked(recent, pending):
            kept = [s for s in sentences if not _invites(s)]
            if len(kept) < len(sentences):
                kept = [s for s in kept if not _NUMBER_USE.match(_plain(s))]
                if _enough(kept):
                    sentences = kept
                    reasons.append("repeat_invite_removed")
        asked_twice = len(out) >= 2 and all(_ends_asking(t) for t in out[-2:])
        if asked_twice or _clipped_again(recent, pending):
            kept = list(sentences)
            while kept and _ends_asking(kept[-1]) and not _invites(kept[-1]):
                kept.pop()
            if len(kept) < len(sentences) and _enough(kept):
                sentences = kept
                reasons.append("question_removed")
        if reasons:
            text = " ".join(sentences)
    third_da = len(out) >= 2 and all(_opens_da(t) for t in out[-2:])
    if _opens_da(text) and not respectful and (relationship == "friend" or third_da):
        rest = re.sub(r"^\s*Dạ(?!\w)[\s,.!]*", "", text)
        if rest:
            text = _capital(rest)
            reasons.append("da_removed")
    return text, reasons


def needs_owner(text: str, pending, *, as_owner: bool, disclose: bool) -> list[str]:
    """Why this reply must wait for the owner ('' list: nothing)."""
    reasons: list[str] = []
    if _INSULT.search(text or ""):
        # Phần 13.1: never "mày/tao", whoever the contact is. A real run sent one to a friend.
        reasons.append("rude_pronoun")
    if not as_owner:
        return reasons
    if _OWNER_PROMISE.search(text or ""):
        reasons.append("owner_promise")
    latest = _plain(" ".join(m.content or "" for m in pending))
    if not disclose and _ASKS_IF_BOT.search(latest):
        reasons.append("asks_if_bot")
    return reasons
