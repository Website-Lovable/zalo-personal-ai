"""Nhận biết câu xin quà trong nhóm, chấp nhận mọi kiểu gõ của khách.

Anh Sơn 16/12/2026: từ khóa là "QUÀ" (thay cho "XIN"), khách reply tin quà hoặc gõ
"@<tên trợ lý> QUÀ"; và "dù viết hoa hay viết thường, dù lỗi chính tả có sai, nhưng đúng
mạch logic vụ việc thì vẫn thực thi gửi quà". Nên ở đây bỏ dấu, bỏ hoa thường, bỏ các từ
đệm, rồi mới xét - "QUA", "Quạ", "Quả", "nhận quà", "quà tặng", "xin quà", "Quà AI" đều tính.

Khó nhất là chữ "quá" (rất hay dùng: "hay quá", "đắt quá") bỏ dấu cũng thành "qua", và "qua"
còn nghĩa khác ("hôm qua", "gửi qua Zalo"). Vì vậy một chữ "qua" đứng trơ chỉ được tính khi
trong tin KHÔNG còn từ có nghĩa nào khác ngoài các từ đệm; còn câu dài thì phải khớp một cụm
rõ nghĩa ("xin quà", "nhận quà", "quà tặng"...).
"""

from __future__ import annotations

import re
import unicodedata

GIFT_WORD = "qua"

#: Cụm nói rõ là xin quà, tính cả trong câu dài.
ASK_PHRASES = (
    "xin qua",
    "nhan qua",
    "qua tang",
    "tang qua",
    "cho qua",
    "muon qua",
    "lay qua",
    "can qua",
    "qua ai",
    "qua di",
)

#: Cụm có chữ "qua" nhưng không phải xin quà - chặn trước mọi cụm trên.
NOT_ASK_PHRASES = (
    "gui qua",
    "chuyen qua",
    "qua zalo",
    "qua tin nhan",
    "hom qua",
    "tuan qua",
    "thang qua",
    "nam qua",
    "vua qua",
    "bo qua",
    "ket qua",
    "hieu qua",
    "qua trinh",
    "thong qua",
    "di qua",
    "ghe qua",
    "ngang qua",
    "vuot qua",
    "xem qua",
    "nghe qua",
    "doc qua",
    "nhin qua",
    "luot qua",
    "qua duong",
    "qua mat",
    "qua tai",
)

#: Từ đệm: có mặt cũng không làm tin mất nghĩa "xin quà".
FILLERS = {
    "a",
    "ah",
    "ak",
    "ạ",
    "anh",
    "chi",
    "cho",
    "co",
    "con",
    "cua",
    "duoc",
    "em",
    "gui",
    "la",
    "minh",
    "mot",
    "muon",
    "nha",
    "nhan",
    "nhe",
    "oi",
    "qua",
    "so",
    "toi",
    "tui",
    "vang",
    "voi",
    "xin",
    "ai",
    "bot",
    "zalo",
    "zalobot",
    "day",
    "nay",
    "1",
    "2",
    "da",
    "de",
    "y",
}

#: Lệnh dừng của thành viên: anh Sơn chốt 17/12/2026 GIỮ NGUYÊN chữ DỪNG viết hoa, để một
#: câu đời thường có chữ "dừng" không tắt chương trình của cả nhóm.
STOP_PATTERN = re.compile(r"(?:^|\s)(DỪNG|DUNG LAI|DỪNG LẠI)(?:$|[\s.!,])")


def has_phrase(plain: str, phrase: str) -> bool:
    """Cụm ``phrase`` có trong câu đã chuẩn hoá không, tính theo TỪ chứ không theo chuỗi con.

    Tính theo chuỗi con thì "dừng lại" dính cụm "đúng là" ("dung la"), nên phải chặn ở ranh
    giới từ.
    """
    return re.search(rf"(?:^|\s){re.escape(phrase)}(?:$|\s)", plain) is not None


def normalize(text: str) -> str:
    """Bỏ dấu, bỏ hoa thường, bỏ ký tự lạ - để "Quà", "QUA", "Quạ", "quả" về cùng một chữ."""
    lowered = (text or "").lower().replace("đ", "d")
    stripped = unicodedata.normalize("NFD", lowered)
    plain = "".join(ch for ch in stripped if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", plain)).strip()


#: Từ không bao giờ là một phần của tên được @, nên mention dừng ở đây.
STOP_MENTION_WORDS = {
    "qua",
    "xin",
    "nhan",
    "tang",
    "cho",
    "em",
    "minh",
    "toi",
    "tui",
    "anh",
    "chi",
    "con",
    "muon",
    "lay",
    "can",
    "dung",
}


def strip_mentions(text: str) -> str:
    """Bỏ phần "@Tên Trợ Lý" khỏi tin.

    Zalo gửi mention về dưới dạng chữ thường ("@Tro Ly Sonai QUÀ"), mà tên hiển thị trên
    Zalo có thể khác tên trợ lý đã đặt trong nhóm, nên không thể chỉ dựa vào danh sách tên.
    Ở đây bỏ chữ bắt đầu bằng "@" cùng các chữ viết hoa đi liền sau nó - dừng lại ngay khi
    gặp một chữ mang nghĩa xin quà ("QUÀ", "XIN"...) để không nuốt mất từ khóa.
    """
    tokens = (text or "").split()
    kept: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if not token.startswith("@"):
            kept.append(token)
            i += 1
            continue
        i += 1  # bỏ chính chữ có "@"
        while i < len(tokens):
            nxt = tokens[i]
            plain = normalize(nxt)
            if not plain or plain in STOP_MENTION_WORDS or not nxt[:1].isupper():
                break
            i += 1
    return " ".join(kept)


def _tokens_without_names(text: str, names=()) -> list[str]:
    """Bỏ tên trợ lý khỏi tin, vì "@AI SoNai QUÀ" là gõ đúng cú pháp anh dặn."""
    name_tokens = set()
    for name in names:
        name_tokens.update(normalize(name).split())
    return [t for t in normalize(strip_mentions(text)).split() if t and t not in name_tokens]


def is_gift_request(text: str, names=()) -> bool:
    """Tin này có phải là xin quà không."""
    plain = normalize(strip_mentions(text))
    if GIFT_WORD not in plain.split():
        return False
    if any(has_phrase(plain, phrase) for phrase in NOT_ASK_PHRASES):
        return False
    if any(has_phrase(plain, phrase) for phrase in ASK_PHRASES):
        return True
    # Chữ "qua" đứng trơ: chỉ tính khi không còn từ mang nghĩa nào khác (tránh "hay quá").
    rest = [t for t in _tokens_without_names(text, names) if t not in FILLERS]
    return not rest


def is_stop_command(text: str, names=()) -> bool:
    """Thành viên bảo trợ lý dừng đăng trong nhóm này.

    Anh Sơn chốt 17/12/2026 (thẻ quyết định): chỉ chữ DỪNG VIẾT HOA mới dừng. Bản nới cho chữ
    thường đã được gỡ bỏ, vì "dừng xe", "dừng lại chỗ kia" dễ tắt nhầm chương trình cả nhóm.
    ``names`` giữ lại cho khớp chữ ký, không dùng tới.
    """
    return bool(STOP_PATTERN.search(text or ""))


#: Lời cảm ơn sau khi nhận quà (anh Sơn 16/12/2026: thả tim rồi chốt một câu là xong).
THANKS_WORDS = {
    "cam",
    "on",
    "thanks",
    "thank",
    "you",
    "tks",
    "thks",
    "ty",
    "oke",
    "ok",
    "okie",
    "tuyet",
    "hay",
    "xin",
    "biet",
    "qua",
    "nhieu",
    "lam",
    "huu",
    "ich",
    "tot",
    "dep",
    "chuan",
    "great",
    "good",
    "nice",
    "roi",
    "haha",
    "hihi",
    "vang",
    "day",
    "oi",
    "wa",
    "um",
    "u",
}

#: Cụm chắc chắn là cảm ơn, tính cả trong câu dài ("cảm ơn em nhiều nhé").
THANKS_PHRASES = (
    "cam on",
    "cam ta",
    "thank you",
    "thanks",
    "tks",
    "da nhan duoc",
    "nhan duoc roi",
)

#: Khách hỏi sang tư vấn / khóa học / phần mềm / giải pháp AI -> KHÔNG kết thúc, tư vấn tiếp
#: rồi xin nhu cầu + số điện thoại để đẩy lead sang CRS (anh Sơn 16/12/2026).
CONSULT_PHRASES = (
    "tu van",
    "khoa hoc",
    "hoc phi",
    "dao tao",
    "giai phap",
    "phan mem",
    "ung dung ai",
    "ap dung ai",
    "trien khai",
    "bao gia",
    "chi phi",
    "dich vu",
    "hop tac",
    "lop hoc",
    "dang ky hoc",
    "demo",
    "cong cu",
    "chatbot",
    "tro ly ai",
    "agent",
    "automation",
    "tu dong hoa",
    "lam sao",
    "the nao",
    "huong dan",
    "co the giup",
)

#: Từ để hỏi: một tin có chúng thì không còn là lời cảm ơn thuần.
QUESTION_WORDS = {
    "gi",
    "sao",
    "nao",
    "bao",
    "khong",
    "ko",
    "a",  # chỉ xét cùng dấu "?" ở dưới
    "the",
    "co",
    "duoc",
    "may",
    "dau",
    "khi",
    "ai",
}


def asks_about_services(text: str) -> bool:
    """Khách hỏi sang tư vấn, khóa học, phần mềm hay giải pháp AI."""
    plain = normalize(text)
    return any(has_phrase(plain, phrase) for phrase in CONSULT_PHRASES)


def is_thanks(text: str) -> bool:
    """Tin này chỉ là lời cảm ơn (không kèm câu hỏi, không hỏi sang chuyện khác).

    Trả lời cho một lời cảm ơn thuần là thả tim + một câu chốt rồi dừng; còn tin vừa cảm ơn
    vừa hỏi ("cảm ơn em, bên mình có khóa học nào không?") thì vẫn là một câu hỏi.
    """
    raw = (text or "").strip()
    if not raw:
        return False
    if "?" in raw:
        return False
    if asks_about_services(raw):
        return False
    plain = normalize(raw)
    if not plain:
        # Tin chỉ có emoji (❤️, 👍) cũng tính là một lời cảm ơn.
        return bool(re.search(r"[\U0001F300-\U0001FAFF☀-➿❤]", raw))
    if not any(has_phrase(plain, phrase) for phrase in THANKS_PHRASES):
        return False
    if is_gift_request(raw):
        return False  # "cảm ơn em, cho xin quà" vẫn là một lượt xin quà
    rest = [t for t in plain.split() if t not in THANKS_WORDS and t not in FILLERS]
    return not rest
