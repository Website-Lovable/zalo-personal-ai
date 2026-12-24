"""Bộ não V5.24/V5.25: the rules Haiku does not keep on its own, checked in code.

The first real run (24/12/2026) showed the model knowing these rules and still breaking them:
inviting for a phone number again and again, ending every turn with a question, opening every
turn with "Dạ", promising things in the owner's name, saying a case was passed on when it was
not. V5.25 (anh Sơn's grading of that run) adds: ask for name and number at most twice, with a
word about what the number is for, ask the name once a number arrives, and ask right away
when the contact is in a hurry or upset. Three kinds of help live here:

- ``hints``: one line each, added to the turn's prompt, only when the chat calls for it;
- ``polish``: small edits to the finished reply (drop an invite that is not due, a third
  question or "Dạ" in a row; add the name question or the invite that is missing);
- ``needs_owner`` and ``claims_handoff``: replies that must wait for the owner.

Only used for tenants that run this brain (brain524.enabled).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import brain524, safety
from .safety import fold

# "để lại tên", "xin số", "tên và số điện thoại"... (folded, accents removed).
_INVITE = re.compile(
    r"de lai (?:giup em )?(?:ten|so|sdt)(?!\w)"
    r"|(?<!\w)ten (?:va|voi) (?:so(?! tien| luong| tai khoan| hoa don| don| nha)|sdt)(?!\w)"
    r"|(?<!\w)xin (?:lai )?(?:so dien thoai|so cua|sdt)(?!\w)"
    r"|(?<!\w)xin (?:lai )?so(?= nhe(?!\w)| a(?!\w)|$)"
    r"|(?<!\w)cho (?:em|chau) (?:xin )?(?:so dien thoai|so cua|so nhe|sdt)(?!\w)"
)
#: A sentence that only explains the invite ("Số chỉ dùng cho việc tư vấn này thôi ạ.").
_NUMBER_USE = re.compile(
    r"^so (?:cua (?:anh|chi|co|chu|bac) )?chi (?:dung|de)(?!\w)"
    # "Chưa tiện thì mình cứ nói tiếp" leans on the invite before it.
    r"|^(?:con )?(?:anh |chi |co |chu |bac )?chua tien thi(?!\w)"
)
#: The reply already says what the number is for.
_REASSURES = re.compile(r"(?<!\w)(?:chi dung|chi de|chi goi|bao mat|khong chuyen cho)(?!\w)")
#: The contact brings contact details up again: inviting is fine then.
_CONTACT_TALK = re.compile(r"(?<!\w)(?:goi|lien he|so dien thoai|sdt|dang ky)(?!\w)")
_PHONE = re.compile(r"(?<!\d)0(?:[ .\-]?\d){9}(?!\d)")
#: A clear "no" to giving the number, whenever it is said.
_REFUSES = re.compile(
    r"(?<!\w)(?:khong|ko|k) (?:muon )?(?:cho|de|dua|gui) (?:lai )?(?:so|sdt)(?!\w)"
    r"|(?<!\w)so bi (?:goi|lam phien)(?!\w)"
    r"|(?<!\w)(?:khong|ko|k) muon (?:bi )?goi(?!\w)"
    r"|(?<!\w)dung goi(?!\w)"
    r"|(?<!\w)ngai (?:de|cho) (?:lai )?(?:so|sdt)(?!\w)"
)
#: A soft "no", only meaningful once the number has been asked for.
_PUTS_OFF = re.compile(
    r"^\W*(?:thôi|chưa cần|không cần|không đâu|để sau|để (?:anh|chị|cô|chú|tôi|mình|a|c) "
    r"(?:xem|suy nghĩ|tính|cân nhắc))(?!\w)"
    r"|^\W*(?:ừ\s+)?để (?:anh|chị|cô|chú|a|c) (?:xem|suy nghĩ|tính)(?!\w)"
    r"|^\W*(?:không|ko|k)(?:\s+(?:em|e|nhé|đâu))?\W*$",
    re.I,
)
_URGENT = re.compile(
    r"(?<!\w)gấp(?!\s+(?:đôi|ba|rưỡi|lần))"
    r"|(?<!\w)gọi (?:lại )?(?:ngay )?(?:cho )?(?:a|anh|c|chị|tôi|mình|cô|chú|bác)(?!\w)",
    re.I,
)
_WANTS_START = re.compile(r"(?<!\w)(?:đăng ký|lịch học|bắt đầu thế nào|học ở đâu)(?!\w)", re.I)
_PAIN = re.compile(
    r"(?<!\w)(?:mệt|mất|sót|chậm|khó|vướng|quên|chán|dồn|về muộn|không kịp)(?!\w)", re.I
)
#: "muốn xóa thì cứ nhắn em": anh Sơn found it unreal (V5.25).
_DELETE_OFFER = re.compile(
    r"(?<!\w)(?:muốn|cần)\s+(?:em\s+)?(?:xóa|xoá)(?:\s+(?:số|thông tin)|\s+thì)(?!\w)", re.I
)
#: Words that commit the account owner to doing something (role "as myself").
_OWNER_PROMISE = re.compile(
    r"(?<!\w)(?:sẽ|đang (?:nghĩ cách |tìm cách )?thu xếp(?: để)?)\s+"
    r"(?:về|đến|qua|gửi|chuyển|đón|mua|gọi|lo|thu xếp|ghé|đưa|trả)(?!\w)"
    r"|(?<!\w)(?:về|đến|qua)\s+(?:ngay|liền)(?!\w)"
    r"|(?<!\w)đang (?:nghĩ cách |tìm cách )?thu xếp(?!\w)"
    r"|(?<!\w)sắp xếp(?: để)?\s+đi thăm(?!\w)",
    re.I,
)
#: In a family chat, "con về phụ mẹ" is a promise too, whoever the account says it is.
_FAMILY_PROMISE = re.compile(
    r"(?<!\w)(?:con|bố|mẹ|ba)\s+(?:sẽ\s+)?về\s+(?:phụ|giúp|chở|đón|thăm)(?!\w)", re.I
)
#: The contact calls this account "bố"/"mẹ": it never opens with "Dạ" to them.
_CALLED_PARENT = re.compile(
    r"(?:^|[.!?,]\s*)(?:bố|mẹ|ba|má)\s+ơi(?!\w)|(?<!\w)(?:rồi|ạ)\s+(?:bố|mẹ)\W*$"
    r"|(?<!\w)(?:bố|mẹ)\s+ạ\W*$",
    re.I,
)
#: The contact speaks of themself as the child ("Con được tăng lương", not "Con ơi").
_SPEAKS_AS_CHILD = re.compile(r"(?:^|[.!?,:]\s*)con\s+(?!ơi(?!\w))\w+", re.I)
#: The account answering as if it were the child.
_ANSWERS_AS_CHILD = re.compile(
    r"^\W*dạ\s+con(?!\w)|(?<!\w)con\s+(?:nhận được|báo\s+(?:bố|mẹ)|sẽ\s+báo)(?!\w)", re.I
)
_CONTACT_IS_MOTHER = re.compile(r"(?<!\w)mẹ\s+(?:hỏi|gọi|nhắn|đây|bảo|muốn|nấu)(?!\w)", re.I)
#: A mother writes to this account: the owner is her child, so there is no "bố" to report to.
_OWNER_CALLED_BO = re.compile(
    r"(?<!\w)(?:hỏi lại|báo(?:\s+ngay)?(?:\s+cho)?|trợ lý của)\s+bố(?!\w)", re.I
)
#: A track record the brain never gave: "bên em đã giúp nhiều nơi", "bên em gặp nhiều rồi".
_INVENTED = re.compile(
    r"(?<!\w)(?:bên\s+(?:em|cháu|mình)|em|cháu)\s+(?:(?:cũng|đã|từng)\s+){0,2}"
    r"(?:giúp|gỡ|làm|triển khai|đào tạo|hỗ trợ|xử lý|gặp)\s+(?:cho\s+)?(?:rất\s+|khá\s+)?"
    r"(?:nhiều|hoài|suốt|hàng trăm|mấy chục)(?!\w)",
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
#: A number of something the contact told us ("20 người", "8 kiểu file").
_DETAIL = re.compile(
    r"(?<!\w)(?:\d+|hai mươi|ba mươi|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười)\s+"
    r"(?:người|bạn|đứa|nhân viên|kiểu file|file|kênh|phòng|lớp|khách|chi nhánh)(?!\w)",
    re.I,
)

# ------------------------------------------------------------------ has the contact said a name?
_UPPER = "A-ZĐÂĂÊÔƠƯÁÀẢÃẠÉÈẺẼẸÍÌỈĨỊÓÒỎÕỌÚÙỦŨỤÝỲỶỸỴ"
_NAMED = re.compile(
    rf"(?i:\b(?:tên|mình là|anh là|chị là|em là|cô là|chú là|bác là|tôi là))\s+(?i:là\s+)?"
    rf"[{_UPPER}]\w*"
)
_TITLED = re.compile(rf"(?i:\b(?:anh|chị|cô|chú|bác))\s+[{_UPPER}]\w+")
_CAPITALIZED = re.compile(rf"(?<!\w)[{_UPPER}]\w*")
#: Capitalized words that open a message without being a name.
_NOT_NAMES = frozenset(
    "số sđt sdt đt gọi anh chị em cô chú bác ông bà ok oke đây dạ vâng alo zalo cho liên có nhờ "
    "thế ừ nhé điện mình tôi chào cảm sau chiều sáng tối mai nay nhanh gấp đó đấy à nhắn hỏi "
    "khi nếu còn rồi thì xin phone liên_hệ a c e".split()
)


@dataclass(frozen=True)
class _Invites:
    count: int = 0
    unanswered: bool = False  # the last thing we said was the invite
    refused: bool = False
    phone: bool = False


def _plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", fold(text or "")))


def _invites(text: str) -> bool:
    return bool(_INVITE.search(_plain(_QUOTED.sub(" ", text or ""))))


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


def _invite_state(recent) -> _Invites:
    count, refused, phone, unanswered = 0, False, False, False
    for message in recent:
        text = message.content or ""
        if not text.strip():
            continue
        if message.direction == "outbound":
            unanswered = _invites(text)
            count += unanswered
            continue
        phone = phone or bool(_PHONE.search(text))
        if _REFUSES.search(_plain(text)) or (count and _PUTS_OFF.search(text.strip())):
            refused = True
    return _Invites(count, unanswered, refused, phone)


def _latest(pending) -> str:
    return "\n".join(m.content or "" for m in pending)


def _urgent(latest: str) -> bool:
    """In a hurry or upset: the call has to be offered now (V5.25 9.5)."""
    return bool(_URGENT.search(latest)) or brain524.upset(latest)


def _invite_blocked(recent, pending) -> bool:
    """Would asking for the number now break "at most twice, never after a no"?"""
    state = _invite_state(recent)
    latest = _latest(pending)
    if state.phone:
        return True
    plain = _plain(latest)
    if _CONTACT_TALK.search(plain) and not _REFUSES.search(plain):
        return False  # they bring the call up themselves
    if state.refused or state.count >= 2:
        return True
    return state.unanswered and not _urgent(latest)


def name_given(recent) -> bool:
    """The contact has typed their own name in this chat (the Zalo display name is not it)."""
    asked = False
    for message in recent:
        text = (message.content or "").strip()
        if message.direction == "outbound":
            asked = bool(re.search(r"(?<!\w)tên(?!\w)", text, re.I)) if text else asked
            continue
        if _NAMED.search(text):
            return True
        bare = _PHONE.sub(" ", text)
        if bare != text and _TITLED.search(bare):
            return True
        words = [w for w in _CAPITALIZED.findall(bare) if w.lower() not in _NOT_NAMES]
        if words and (bare != text or (asked and len(text.split()) <= 4)):
            return True
    return False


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
    me: str = "em",
    you: str = "anh/chị",
) -> list[str]:
    """``respectful``: an elder or family, where "Dạ" stays right."""
    latest = _latest(pending)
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
    elif relationship == "family":
        lines.append(
            "Đây là người nhà và bạn là trợ lý: tin đầu nói rõ mình là trợ lý, không nói "
            "'con đang bận', không hứa thay chủ (sẽ về, về phụ). Nhắc tới chủ tài khoản thì gọi "
            "bằng tên, không gọi là 'bố' hay 'mẹ'."
        )
    if _INSULT.search(latest) and group == "customer":
        lines.append(
            "Người này đang nói nặng lời: một câu ghi nhận bình tĩnh, nói đã chuyển chuyên "
            "viên, needs_human true, handoff_reason 'upset'."
        )
    if group != "customer":
        return lines
    lines += _number_hints(recent, pending)
    if _clipped_again(recent, pending):
        lines.append(
            "Khách chỉ đáp cụt nhiều lần: thôi gợi, không đoán thêm, không hỏi. Một câu ngắn "
            "để cửa mở, hoặc chỉ thả like."
        )
    if out and _ends_asking(out[-1]):
        lines.append(
            "Tin trước đã kết thúc bằng câu hỏi: tin này kết bằng câu kể. Khách vừa trả lời thì "
            "dùng câu trả lời đó, không hỏi lại điều ấy."
        )
    if len(out) >= 2 and not respectful and all(_opens_da(t) for t in out[-2:]):
        lines.append("Hai tin trước đã mở bằng 'Dạ': tin này vào thẳng nội dung.")
    told = sorted({m.group(0).lower() for t in out for m in _DETAIL.finditer(t)})
    if told:
        lines.append(f"Đã nhắc {', '.join(told)} rồi: không nhắc lại con số, chi tiết đó.")
    if returning:
        lines.append(
            "Khách quay lại: chào, nhắc đúng một chuyện cũ rồi hỏi sâu giờ đang vướng gì. Chưa "
            "nói đã chuyển hay đã ghi nhận gì."
        )
    writing = bool(_WRITING.search(_plain(latest)))
    if writing:
        lines.append(
            "Khách nhờ viết: viết ngay bản dùng được trong tin này (để trong ngoặc kép). Tin "
            "nhắn nhắc nợ, email cho khách của họ cũng là việc làm giúp, không phải việc tiền "
            "bạc của bên mình: needs_human false, không hứa ai làm thay họ."
        )
    said = _inbound(recent)
    trade = brain524.trade_line([m.content or "" for m in pending])
    if trade:
        lines.append(
            "Khách vừa nói nghề hoặc việc của mình: dùng dòng nghề bên trên để gọi đúng cảnh."
        )
    elif _TRADE_TALK.search(latest) and not brain524.trade_line(said):
        lines.append(
            "Nghề này không có trong bản đồ nghề: nói thật một câu là em chưa rành nghề này, "
            "mời khách kể một buổi làm có những việc gì. Không tự đoán việc trong nghề."
        )
    if not writing and (trade or _PAIN.search(latest)):
        lines.append(
            f"Việc khách đang vướng: chỉ nói bên {me} có cách, không bày các bước làm, câu "
            "lệnh, công thức hay công cụ."
        )
    return lines


def _number_hints(recent, pending) -> list[str]:
    """Where the chat stands on name and number (V5.25 9.5): at most one line."""
    state = _invite_state(recent)
    latest = _latest(pending)
    if _PHONE.search(latest):
        ask = "" if name_given(recent) else " Hỏi tên ngay trong tin này."
        return [f"Khách vừa gửi số: cảm ơn, không đọc lại số, không hỏi lại số.{ask}"]
    if state.phone:
        return ["Khách đã cho số rồi: không xin lại."]
    if state.refused:
        return [
            "Khách đã từ chối cho số: không xin nữa. Khách nêu lo ngại thì trấn an một câu. "
            "Vẫn giúp như thường."
        ]
    if state.count >= 2:
        return ["Đã xin số hai lần: không xin nữa, trừ khi khách tự nhắc chuyện liên hệ."]
    now = _urgent(latest) or safety.about_price(latest) or _WANTS_START.search(latest)
    if now and not (state.unanswered and not _urgent(latest)):
        return [
            "Xin tên và số điện thoại ngay trong tin này để chuyên viên gọi, kèm một câu số "
            "chỉ dùng cho việc này."
        ]
    if state.unanswered:
        return [
            "Vừa xin số mà khách nói sang ý khác: đáp ý đó và hỏi sâu thêm một điều về việc "
            "đang vướng, tin này chưa xin lại."
        ]
    if state.count == 1:
        return [
            "Đã xin số một lần mà khách chưa cho: rõ thêm nhu cầu rồi thì xin lại tên và số "
            "đúng một lần cuối, trấn an số chỉ dùng cho việc này và khách chọn giờ nghe."
        ]
    if sum(len(_plain(t).split()) >= 4 for t in _inbound(recent)) >= 2:
        return [
            "Đã rõ việc khách vướng thì nói bên mình có cách rồi xin tên và số điện thoại, kèm "
            "một câu số chỉ dùng cho việc này."
        ]
    return []


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_END.split(text) if s.strip()]


def _enough(sentences: list[str]) -> bool:
    """Something worth sending is left."""
    return len(_plain(" ".join(sentences)).split()) >= 4


def _without_delete_offer(text: str) -> str:
    """Drop the "muốn xóa thì nhắn em" clause, or its whole sentence."""
    kept = []
    for sentence in _sentences(text):
        found = _DELETE_OFFER.search(sentence)
        if not found:
            kept.append(sentence)
            continue
        cut = sentence.rfind(",", 0, found.start())
        if cut > 0:
            ending = " ạ." if re.search(r"(?<!\w)ạ\W*$", sentence) else "."
            kept.append(sentence[:cut].rstrip() + ending)
    return " ".join(kept)


def _without_invented(text: str) -> str:
    """Drop the clause that claims a track record, keeping the rest of its sentence."""
    kept = []
    for sentence in _sentences(text):
        if not _INVENTED.search(sentence) or _ends_asking(sentence) and "," not in sentence:
            kept.append(sentence)
            continue
        ending = re.search(r"[.!?…]*$", sentence).group(0) or "."
        clauses = re.split(r",\s+", sentence.rstrip(".!?…"))
        rest = ", ".join(c for c in clauses if not _INVENTED.search(c)).strip()
        if rest:
            kept.append(_capital(rest) + ending)
    return " ".join(kept)


def _address(text: str, you: str) -> str:
    """ "anh/chị" only until the reply itself has chosen one of the two."""
    if you != "anh/chị":
        return you
    anh = bool(re.search(r"(?<![\w/])anh(?![\w/])", text, re.I))
    chi = bool(re.search(r"(?<![\w/])chị(?![\w/])", text, re.I))
    if anh != chi:
        return "anh" if anh else "chị"
    return you


def polish(
    text: str,
    recent,
    pending,
    *,
    group: str,
    relationship: str = "unknown",
    respectful: bool = False,
    me: str = "em",
    you: str = "anh/chị",
) -> tuple[str, list[str]]:
    """The reply with what is not due taken out and what is missing added."""
    reasons: list[str] = []
    text = (text or "").strip()
    if not text:
        return text, reasons
    out = _outbound(recent)
    latest = _latest(pending)
    keep_lines = "\n" in text  # a list or a quoted draft: leave its shape alone
    if group == "customer" and not keep_lines:
        if "xoa" not in _plain(latest) and _DELETE_OFFER.search(text):
            cut = _without_delete_offer(text)
            if cut:
                text = cut
                reasons.append("delete_offer_removed")
        if _INVENTED.search(text):
            cut = _without_invented(text)
            if _enough(_sentences(cut)):
                text = cut
                reasons.append("invented_claim_removed")
        sentences = _sentences(text)
        changed = False
        if _invite_blocked(recent, pending):
            kept = [s for s in sentences if not _invites(s)]
            if len(kept) < len(sentences):
                kept = [s for s in kept if not _NUMBER_USE.match(_plain(s))]
                if _enough(kept):
                    sentences = kept
                    changed = True
                    reasons.append("repeat_invite_removed")
        asked_twice = len(out) >= 2 and all(_ends_asking(t) for t in out[-2:])
        if asked_twice or _clipped_again(recent, pending):
            kept = list(sentences)
            while kept and _ends_asking(kept[-1]) and not _invites(kept[-1]):
                kept.pop()
            if len(kept) < len(sentences) and _enough(kept):
                sentences = kept
                changed = True
                reasons.append("question_removed")
        if changed:
            text = " ".join(sentences)
    third_da = len(out) >= 2 and all(_opens_da(t) for t in out[-2:])
    child = relationship == "family" and any(
        _CALLED_PARENT.search(m.content or "") for m in pending
    )
    strip_da = child or (not respectful and (relationship == "friend" or third_da))
    if _opens_da(text) and strip_da:
        # "Dạ anh, anh cứ..." must not become "Anh, anh cứ...".
        rest = re.sub(r"^\s*Dạ(?!\w)(?:\s+(?:anh|chị|cô|chú|bác|em)\s*,)?[\s,.!]*", "", text)
        if rest:
            text = _capital(rest)
            reasons.append("da_removed")
    if group == "customer":
        text = _with_number(text, recent, pending, reasons, me=me, you=you)
    return text, reasons


def _with_number(text: str, recent, pending, reasons: list[str], *, me: str, you: str) -> str:
    """Add what V5.25 9.5 asks for and the model left out."""
    latest = _latest(pending)
    state = _invite_state(recent)
    you = _address(text, you)
    separator = "\n" if "\n" in text else " "
    if _PHONE.search(latest):
        if not name_given(recent) and not re.search(r"(?<!\w)tên(?!\w)", text, re.I):
            reasons.append("name_asked")
            return f"{text}{separator}{_capital(you)} cho {me} xin tên để bên {me} gọi cho đúng ạ."
        return text
    if state.phone or state.refused:
        return text
    plain = _plain(text)
    if not _invites(text):
        if state.count == 0 and _urgent(latest):
            reasons.append("urgent_invite_added")
            return (
                f"{text}{separator}{_capital(you)} cho {me} xin tên với số điện thoại để bên {me} "
                "gọi lại cho kịp, số chỉ dùng để xử lý đúng việc này ạ."
            )
        return text
    if not _REASSURES.search(plain):
        reasons.append("number_use_added")
        return f"{text}{separator}Số của {you} chỉ dùng để tư vấn đúng việc này thôi ạ."
    return text


def _role_reversed(text: str, pending, recent, *, as_owner: bool, family: bool) -> bool:
    """The reply takes the wrong seat in a parent and child chat."""
    said = [m.content or "" for m in pending]
    if as_owner:
        child = any(_SPEAKS_AS_CHILD.search(t) or _CALLED_PARENT.search(t) for t in said)
        return child and bool(_ANSWERS_AS_CHILD.search(text))
    if not family:
        return False
    mother = any(_CONTACT_IS_MOTHER.search(t) for t in [*_inbound(recent), *said])
    return mother and bool(_OWNER_CALLED_BO.search(text))


def needs_owner(
    text: str,
    pending,
    *,
    as_owner: bool,
    disclose: bool,
    family: bool = False,
    recent=(),
) -> list[str]:
    """Why this reply must wait for the owner ('' list: nothing)."""
    reasons: list[str] = []
    if _INSULT.search(text or ""):
        # Phần 13.1: never "mày/tao", whoever the contact is. A real run sent one to a friend.
        reasons.append("rude_pronoun")
    if family and _FAMILY_PROMISE.search(text or ""):
        reasons.append("owner_promise")
    if _INVENTED.search(text or ""):
        reasons.append("invented_claim")
    if _role_reversed(text or "", pending, recent, as_owner=as_owner, family=family):
        reasons.append("role_reversed")
    if not as_owner:
        return reasons
    if _OWNER_PROMISE.search(text or "") and "owner_promise" not in reasons:
        reasons.append("owner_promise")
    latest = _plain(" ".join(m.content or "" for m in pending))
    if not disclose and _ASKS_IF_BOT.search(latest):
        reasons.append("asks_if_bot")
    return reasons


_CLAIM = re.compile(
    r"(?<!\w)(?:em|cháu|con|mình)\s+(?:đã|vừa)\s+(?:chuyển(?!\s+khoản)|báo(?!\s+giá))(?!\w)"
    r"|(?<!\w)(?:đã|vừa)\s+(?:được\s+)?(?:chuyển|gửi|báo)(?:\s+\w+){0,4}?\s+"
    r"(?:chuyên viên|người phụ trách|bộ phận|thầy(?!\s*ơi))(?!\w)"
    r"|(?<!\w)đã\s+ghi[^.!?…]{0,80}?(?<!\w)chuyển\s+(?:chuyên viên|cho|sang)(?!\w)"
    r"|(?<!\w)chuyển(?:\s+(?:chuyên viên|người phụ trách|thầy(?:\s+\w+)?))?\s+rồi(?!\w)"
    r"|^\W*đã\s+chuyển(?!\s+khoản)(?!\w)",
    re.I,
)
#: "bên em sẽ gọi anh", "ghi lại để chuyên viên gọi": somebody is said to be coming.
_PROMISES_CALL = re.compile(
    r"(?<!\w)(?:chuyên viên|người phụ trách|bên (?:em|cháu)|thầy(?:\s+sơn)?)"
    r"(?:\s+(?!để(?!\w))[^\s,.!?…]+){0,3}?\s+sẽ\s+(?:gọi|liên hệ)(?!\w)"
    r"|(?<!\w)(?:ghi\s+(?:lại|nhận|đầy đủ)|cập nhật)[^,.!?…]{0,40}?(?<!\w)(?:để|và)\s+"
    r"(?:chuyên viên|người phụ trách|thầy(?:\s+sơn)?)(?:\s+[^\s,.!?…]+){0,2}?\s+"
    r"(?:gọi|liên hệ)(?!\w)",
    re.I,
)
_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”")


def claims_handoff(text: str) -> bool:
    """The reply says the case has been passed on (a quoted draft for the contact aside)."""
    for sentence in _sentences(_QUOTED.sub(" ", text or "")):
        if _ends_asking(sentence) or re.search(r"(?<!\w)(?:nếu|khoản)(?!\w)", sentence, re.I):
            continue
        if _CLAIM.search(sentence):
            return True
        if _PROMISES_CALL.search(sentence) and not _invites(sentence):
            return True
    return False
