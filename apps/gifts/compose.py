"""Soạn bài quà 9h. Viết bằng mã, không nhờ LLM.

Lý do: bài quà đi vào nhóm khách thật nên không được phép có số liệu hay lời hứa do AI tự
nghĩ ra (CLAUDE.md quy tắc 3). Mọi chữ ở đây lấy từ đúng dòng quà trong bảng của chủ.
"""

from __future__ import annotations

from .models import GiftItem, GiftPost

SLOT_LABEL = {
    GiftPost.Slot.TUE: "Thứ Ba",
    GiftPost.Slot.THU: "Thứ Năm",
    GiftPost.Slot.SAT: "Thứ Bảy",
}

#: Thứ tự 3 lượt trong tuần.
SLOT_ORDER = (GiftPost.Slot.TUE, GiftPost.Slot.THU, GiftPost.Slot.SAT)

#: Ký tự đánh dấu chỗ ký tên; mỗi nhóm có cách xưng hô riêng nên chữ ký ghép lúc gửi.
SIGNATURE_MARK = "{chu_ky}"
#: Chỗ giữ tên trợ lý trong câu hướng dẫn gõ "@<tên> QUÀ" - cũng ghép theo từng nhóm.
NAME_MARK = "{ten_tro_ly}"


def build_post_text(
    gift: GiftItem,
    *,
    slot: str,
    department: str,
    next_department: str = "",
    next_slot: str = "",
    number: int = 1,
) -> str:
    """Bài đăng cho một lượt. Giữ chỗ chữ ký để ghép tên trợ lý của từng nhóm lúc gửi."""
    head = f"🎁 Quà AI 9h {SLOT_LABEL.get(slot, '')} · Quà số {number:02d}"
    if department:
        head += f" · Dành cho phòng {department}"
    # Không viết chữ "@All" vào text: lúc gửi, sidecar tự chèn "@All" ở đầu tin kèm đúng
    # mã nhắc cả nhóm của Zalo (uid "-1"), nên viết tay sẽ thành hai lần.
    lines = [head, "", gift.title.strip()]
    if gift.topic.strip() and gift.topic.strip().lower() not in gift.title.strip().lower():
        lines.append(f"• Chủ đề: {gift.topic.strip()}")
    if gift.gift_type.strip():
        lines.append(f"• Dạng quà: {gift.gift_type.strip().lower()}")
    lines += [
        "",
        (
            "Anh chị cần thì reply tin này và soạn chữ QUÀ, "
            f"hoặc gõ “@{NAME_MARK} QUÀ”, em gửi vào Zalo riêng ạ."
        ),
    ]
    if next_department:
        other = SLOT_LABEL.get(next_slot, "")
        lines.append(
            f"{other} tới: quà cho phòng {next_department}."
            if other
            else f"Lượt tới: quà cho phòng {next_department}."
        )
    lines.append(f"— {SIGNATURE_MARK}")
    return "\n".join(lines)


def intro_text() -> str:
    """Tin tự giới thiệu lần đầu vào một nhóm mới.

    Anh Sơn 16/12/2026: "Lần đầu tiên khi được đưa vào nhóm zalo, cần phải tự giới thiệu mình
    là ai, vai trò của mình là gì, hỗ trợ cho mọi người những gì, mang đến giá trị gì cho mọi
    người trong nhóm, lịch làm việc và gửi tự động thế nào... ngắn gọn xúc tích". Viết sẵn bằng
    mã, không nhờ LLM, để không nhóm nào nhận một lời chào khác nhau hay có câu AI tự nghĩ.
    """
    lines = [
        f"Em chào cả nhà ạ! Em là {SIGNATURE_MARK}.",
        "",
        "Em là trợ lý AI trực trong nhóm mình, để:",
        "• Trả lời nhanh câu hỏi anh chị đặt trong nhóm - cứ @ em hoặc nhắn thẳng vào nhóm ạ.",
        (
            "• Tặng quà AI miễn phí: tài liệu, bộ câu lệnh, bảng mẫu dùng được ngay cho "
            "từng phòng ban."
        ),
        "",
        (
            "🎁 Lịch quà: 9h sáng thứ Ba, thứ Năm và thứ Bảy hằng tuần, mỗi lần MỘT món cho "
            "MỘT phòng ban (kinh doanh, kế toán, marketing, vận hành, nhân sự, ban giám đốc)."
        ),
        (
            f"Cách nhận: reply tin quà rồi soạn chữ QUÀ, hoặc gõ “@{NAME_MARK} QUÀ”. "
            "Em gửi quà vào Zalo riêng, nên anh chị kết bạn với em một lần là xong ạ."
        ),
        "",
        (
            "Em chỉ trả lời khi được hỏi, không nhắn làm phiền ai và không chào bán gì. "
            "Nhóm mình muốn em ngừng đăng thì nhắn chữ DỪNG, em dừng ngay ạ."
        ),
        f"— {SIGNATURE_MARK}",
    ]
    return "\n".join(lines)


def text_for_group(post_text: str, intro: str, assistant_name: str = "") -> str:
    """Thay chỗ giữ chữ ký và tên trợ lý bằng cách xưng hô của chính nhóm đó."""
    name = assistant_name.strip() or intro.split(" - ")[0].removeprefix("Em là ").strip()
    return post_text.replace(SIGNATURE_MARK, intro).replace(NAME_MARK, name)


def invite_text(member_name: str, intro: str) -> str:
    """Tin reply mời người vừa xin quà kết bạn để nhận quà qua Zalo riêng."""
    who = member_name.strip() or "anh chị"
    return (
        f"Dạ {who} kết bạn Zalo với em nhé, em gửi quà vào Zalo riêng của mình ạ. "
        f"Kết bạn xong {who} nhắn em một tiếng là em gửi ngay.\n— {intro}"
    )


def delivery_text(gift: GiftItem, intro: str) -> str:
    """Tin nhắn riêng kèm link quà, gửi khi chính khách đã nhắn trước."""
    return (
        f"Dạ em gửi anh chị món quà đã xin trong nhóm ạ:\n"
        f"{gift.title.strip()}\n{gift.file_url}\n"
        "Anh chị mở bằng link này là xem được ngay. Chỗ nào chưa rõ thì nhắn em, "
        f"em hướng dẫn ạ.\n— {intro}"
    )
