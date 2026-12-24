"""Chuẩn hóa chữ tiếng Việt để tìm kiếm.

Người dùng gõ tên nhóm không dấu ("hoc vien") nhưng tên lưu có dấu ("Nhóm học viên số 3"),
nên ô tìm kiếm phải so sánh sau khi bỏ dấu, nếu không thì gõ xong danh sách rỗng.
"""

import unicodedata


def fold(text: str) -> str:
    """Chữ thường, bỏ dấu, gộp khoảng trắng — dùng cho cả từ khóa lẫn dữ liệu đem so."""
    lowered = (text or "").replace("Đ", "D").replace("đ", "d").lower()
    stripped = unicodedata.normalize("NFD", lowered)
    plain = "".join(ch for ch in stripped if unicodedata.category(ch) != "Mn")
    return " ".join(plain.split())
