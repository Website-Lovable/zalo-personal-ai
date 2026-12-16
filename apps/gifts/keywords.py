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
