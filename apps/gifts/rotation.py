"""Xoay vòng bộ phận và chọn quà cho từng lượt đăng.

Rota of 4 weeks from the plan the owner approved (16/12/2026): Kinh doanh and Marketing get
two turns each because they use AI most after the training, the other departments one.
"""

from __future__ import annotations

from datetime import date, timedelta

from .models import GiftItem, GiftPostItem

#: (Thứ Hai, Thứ Năm) của 4 tuần, lặp lại.
ROTA = [
    ("Kinh doanh", "Kế toán"),
    ("Marketing", "Vận hành"),
    ("Kinh doanh", "Nhân sự"),
    ("Marketing", "Ban giám đốc"),
]

#: Từ khoá tìm quà hợp bộ phận trong cột "Nhóm khách"/"Chủ đề" của bảng quà.
DEPARTMENT_HINTS = {
    "Kinh doanh": ["sales", "kinh doanh", "bán hàng", "cskh", "khách"],
    "Kế toán": ["kế toán", "doanh thu", "hóa đơn", "tài chính", "thuế"],
    "Marketing": ["marketing", "quảng cáo", "nội dung", "fanpage", "livestream", "shop"],
    "Vận hành": ["vận hành", "quy trình", "workflow", "tài liệu", "n8n"],
    "Nhân sự": ["nhân sự", "hr", "nội quy", "đào tạo", "nhân viên"],
    "Ban giám đốc": ["giám đốc", "chủ dn", "ban giám đốc", "tổng kết", "kế hoạch"],
}


def week_start(day: date) -> date:
    """Thứ Hai của tuần chứa ``day``."""
    return day - timedelta(days=day.weekday())


def departments_for(week: date, per_slot: int = 1) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Phòng ban của (Thứ Hai, Thứ Năm) tuần ``week``, theo vòng 4 tuần kể từ mốc cố định.

    ``per_slot`` là số món mỗi lượt: 1 thì mỗi lượt đúng một phòng theo lịch xoay vòng; 2-3 thì
    lấy thêm phòng của các tuần kế tiếp, nên trong cùng một tuần không phòng nào bị gọi hai lần.
    """
    index = (week.toordinal() // 7) % len(ROTA)
    flat = [dep for pair in ROTA for dep in pair]
    start = index * 2
    order: list[str] = []
    for step in range(len(flat)):
        dep = flat[(start + step) % len(flat)]
        if dep not in order:
            order.append(dep)
    per_slot = max(1, min(per_slot, len(order) // 2))
    return tuple(order[0::2][:per_slot]), tuple(order[1::2][:per_slot])


def pick_gift(tenant, department: str, exclude_ids=()) -> GiftItem | None:
    """Món quà hợp bộ phận nhất chưa dùng gần đây.

    Chỉ chọn trong số quà đủ điều kiện (ĐÃ DUYỆT + còn bật + có link file); quà chưa đăng lần
    nào được ưu tiên, rồi đến quà đăng lâu nhất.
    """
    ready = [
        gift
        for gift in GiftItem.objects.filter(
            tenant=tenant, approved=True, is_active=True, posted_count=0
        ).exclude(file_url="")
        if gift.pk not in set(exclude_ids)
    ]
    if not ready:
        return None
    hints = [hint.lower() for hint in DEPARTMENT_HINTS.get(department, [])]

    def score(gift: GiftItem) -> tuple[int, int, str]:
        haystack = f"{gift.department} {gift.topic} {gift.title}".lower()
        matches = sum(1 for hint in hints if hint in haystack)
        # Hợp phòng ban nhất đứng trước; cùng mức thì quà mới sản xuất trước, rồi đến mã quà.
        produced = gift.produced_on.toordinal() if gift.produced_on else 0
        return (-matches, -produced, gift.code)

    return sorted(ready, key=score)[0]


def gifts_already_scheduled(tenant) -> list[int]:
    """Id mọi quà đã từng lên lịch - để không bao giờ gửi lại một món lần thứ hai."""
    return list(GiftPostItem.objects.filter(tenant=tenant).values_list("gift_id", flat=True))
