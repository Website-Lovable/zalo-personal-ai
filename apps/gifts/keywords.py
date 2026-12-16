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

#: Lệnh dừng của thành viên, vẫn giữ như cũ: chữ DỪNG viết hoa.
STOP_PATTERN = re.compile(r"(?:^|\s)(DỪNG|DUNG LAI|DỪNG LẠI)(?:$|[\s.!,])")


def normalize(text: str) -> str:
    """Bỏ dấu, bỏ hoa thường, bỏ ký tự lạ - để "Quà", "QUA", "Quạ", "quả" về cùng một chữ."""
    lowered = (text or "").lower().replace("đ", "d")
    stripped = unicodedata.normalize("NFD", lowered)
    plain = "".join(ch for ch in stripped if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", plain)).strip()


def _tokens_without_names(text: str, names=()) -> list[str]:
    """Bỏ tên trợ lý khỏi tin, vì "@AI SoNai QUÀ" là gõ đúng cú pháp anh dặn."""
    name_tokens = set()
    for name in names:
        name_tokens.update(normalize(name).split())
    return [t for t in normalize(text).split() if t and t not in name_tokens]


def is_gift_request(text: str, names=()) -> bool:
    """Tin này có phải là xin quà không."""
    plain = normalize(text)
    if GIFT_WORD not in plain.split():
        return False
    if any(phrase in plain for phrase in NOT_ASK_PHRASES):
        return False
    if any(phrase in plain for phrase in ASK_PHRASES):
        return True
    # Chữ "qua" đứng trơ: chỉ tính khi không còn từ mang nghĩa nào khác (tránh "hay quá").
    rest = [t for t in _tokens_without_names(text, names) if t not in FILLERS]
    return not rest


def is_stop_command(text: str) -> bool:
    return bool(STOP_PATTERN.search(text or ""))
