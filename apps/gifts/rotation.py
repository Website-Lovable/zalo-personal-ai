"""Xoay vòng bộ phận và chọn quà cho từng lượt đăng.

Rota of 4 weeks from the plan the owner approved (16/12/2026): Kinh doanh and Marketing get
two turns each because they use AI most after the training, the other departments one.
"""

from __future__ import annotations

from datetime import date, timedelta

from .models import GiftItem, GiftPost, GiftPostItem

#: Cặp phòng ban của 4 tuần, lặp lại (nguồn để rải cho 3 lượt mỗi tuần).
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


#: Mỗi tuần 3 lượt: 9h thứ Ba, thứ Năm, thứ Bảy.
SLOTS_PER_WEEK = 3


def departments_for(week: date, per_slot: int = 1) -> tuple[tuple[str, ...], ...]:
    """Phòng ban của 3 lượt (thứ Ba, thứ Năm, thứ Bảy) tuần ``week``, theo vòng xoay cố định.

    ``per_slot`` là số món mỗi lượt, mặc định 1 theo yêu cầu của anh Sơn. Trong cùng một tuần
    không phòng ban nào bị gọi hai lần; tuần sau vòng xoay dịch đi để phòng khác đến lượt.
    """
    index = (week.toordinal() // 7) % len(ROTA)
    flat = [dep for pair in ROTA for dep in pair]
    start = index * 2
    order: list[str] = []
    for step in range(len(flat)):
        dep = flat[(start + step) % len(flat)]
        if dep not in order:
            order.append(dep)
    per_slot = max(1, min(per_slot, len(order) // SLOTS_PER_WEEK))
    return tuple(
        tuple(order[slot * per_slot : (slot + 1) * per_slot]) for slot in range(SLOTS_PER_WEEK)
    )


def department_of(gift: GiftItem, fallback: str = "") -> str:
    """Phòng ban mà MÓN QUÀ này thực sự dành cho, đọc từ chính dòng quà.

    Anh Sơn dặn: "Nội dung text gửi zalo phải đúng với quà tặng và đúng với phòng ban mà mình
    cần gửi". Lịch xoay vòng chỉ nói thứ tự ưu tiên; khi kho không còn món hợp phòng đến lượt
    thì phải ghi đúng phòng của món được chọn, không dán nhãn phòng khác lên quà.
    """

    def best_match(text: str) -> str:
        text = text.lower()
        best, best_score = "", 0
        for department, hints in DEPARTMENT_HINTS.items():
            score = sum(1 for hint in hints if hint.lower() in text)
            if score > best_score:
                best, best_score = department, score
        return best

    # Cột phòng ban của chính dòng quà là lời của chủ, thắng mọi suy đoán từ tiêu đề.
    return best_match(gift.department) or best_match(f"{gift.topic} {gift.title}") or fallback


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
    """Id mọi quà đã lên lịch - để không bao giờ gửi lại một món cho khách lần thứ hai.

    Món đã đăng mà vẫn còn ``posted_count = 0`` là món chỉ mới vào nhóm THỬ, nên vẫn được
    xếp lịch lại cho nhóm khách thật (anh Sơn 17/12/2026).
    """
    return list(
        GiftPostItem.objects.filter(tenant=tenant)
        .exclude(post__status=GiftPost.Status.SENT, gift__posted_count=0)
        .values_list("gift_id", flat=True)
    )
