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


def intro_text(added_by: str = "", owner_title: str = "") -> str:
    """Tin tự giới thiệu lần đầu vào một nhóm mới.

    Anh Sơn 16/12/2026: nói rõ mình là ai, ai đưa vào nhóm và giao nhiệm vụ gì, giúp được gì,
    lịch quà và cách nhận quà - giọng thư ký/trợ lý giám đốc: chuyên nghiệp, lịch sự, nhanh
    nhẹn, có chút dí dỏm, mà vẫn ngắn gọn. Viết sẵn bằng mã, không nhờ LLM, để không nhóm nào
    nhận một lời chào khác nhau hay có câu AI tự nghĩ ra.

    ``added_by`` là người vừa thêm trợ lý vào nhóm (đã gồm cả "@" khi @ được thật); để trống
    thì nhắc chính chủ tài khoản (``owner_title``).
    """
    who = (added_by or owner_title or "").strip()
    sent_by = (
        f"Em là trợ lý AI được {who} tạo ra và đưa vào trực nhóm mình, để:"
        if who
        else "Em được đưa vào trực nhóm mình, để:"
    )
    lines = [
        f"Em chào cả nhà ạ! Em là {SIGNATURE_MARK}.",
        "",
        sent_by,
        "• Trả lời nhanh câu hỏi anh chị đặt trong nhóm - cứ @ em hoặc nhắn thẳng vào nhóm ạ.",
        (
            "• Trao giá trị thật về AI: tài liệu, bộ câu lệnh, bảng mẫu dùng được ngay cho "
            "từng phòng ban, em tặng miễn phí."
        ),
        "",
        (
            "🎁 Lịch quà: 9h sáng thứ Ba, thứ Năm và thứ Bảy hằng tuần, mỗi lần MỘT món cho "
            "MỘT phòng ban (kinh doanh, kế toán, marketing, vận hành, nhân sự, ban giám đốc)."
        ),
        (
            f"Cách nhận: reply tin quà rồi soạn chữ QUÀ, hoặc gõ “@{NAME_MARK} QUÀ”. "
            "Em gửi thẳng file quà vào Zalo riêng của anh chị, không cần làm gì thêm ạ."
        ),
        "",
        (
            "Em trực cả ngày, chỉ nói khi được hỏi, không nhắn làm phiền ai và không chào bán "
            "gì. Nhóm mình muốn em ngừng đăng thì nhắn chữ DỪNG, em dừng ngay ạ."
        ),
        f"— {SIGNATURE_MARK}",
    ]
    return "\n".join(lines)


def text_for_group(post_text: str, intro: str, assistant_name: str = "") -> str:
    """Thay chỗ giữ chữ ký và tên trợ lý bằng cách xưng hô của chính nhóm đó."""
    name = assistant_name.strip() or intro.split(" - ")[0].removeprefix("Em là ").strip()
    return post_text.replace(SIGNATURE_MARK, intro).replace(NAME_MARK, name)


def invite_text(member_name: str, intro: str) -> str:
    """Khi KHÔNG gửi riêng được (Zalo của khách chặn tin người lạ) thì mới mời kết bạn.

    Anh Sơn 16/12/2026: không lấy việc kết bạn làm điều kiện nhận quà - chỉ khi Zalo của
    khách chặn tin người lạ, nên quà không sang được, thì mới nói rõ lý do và nhờ kết bạn.
    """
    who = member_name.strip() or "anh chị"
    return (
        f"Dạ em gửi quà vào Zalo riêng của {who} nhưng chưa sang được, vì Zalo của mình đang "
        f"chặn tin nhắn từ người lạ ạ. {who} kết bạn với em một cái rồi nhắn em một tiếng, "
        f"em gửi quà ngay ạ.\n— {intro}"
    )


def delivered_in_group_text(member_name: str, intro: str) -> str:
    """Reply trong nhóm sau khi đã gửi quà: báo để khách mở Zalo riêng ra xem.

    Đầu tin đã @ đúng tên người xin rồi, nên trong thân tin gọi "anh chị" cho tự nhiên -
    nhắc tên đầy đủ hai lần nữa nghe như máy đọc (anh Sơn 17/12/2026).
    """
    return (
        "Dạ em gửi quà vào Zalo riêng của anh chị rồi ạ. Anh chị mở Zalo cá nhân kiểm tra "
        f"giúp em nhé, file mở ra là xem được luôn, không cần cài gì thêm ạ.\n— {intro}"
    )


def no_open_gift_text(intro: str) -> str:
    """Có người xin quà khi trong nhóm chưa có món nào đang mở."""
    return (
        "Dạ nhóm mình chưa có món quà nào đang mở ạ. 9h sáng thứ Ba, thứ Năm và thứ Bảy em "
        "đăng quà mới, anh chị reply tin quà đó rồi soạn chữ QUÀ là em gửi ngay vào Zalo "
        f"riêng ạ.\n— {intro}"
    )


def already_sent_text(intro: str) -> str:
    """Khách xin lại đúng món đã gửi: nhắc họ xem Zalo riêng, không gửi thêm lần nữa."""
    return (
        "Dạ món này em gửi vào Zalo riêng của anh chị rồi ạ, anh chị mở Zalo cá nhân kiểm "
        f"tra giúp em nhé. Chưa thấy thì nhắn em một tiếng, em gửi lại ngay ạ.\n— {intro}"
    )


def delivery_text(gift: GiftItem, intro: str, *, with_file: bool = False) -> str:
    """Tin nhắn riêng trao quà. Có file đính kèm thì không cần dán link lạ vào tin."""
    if with_file:
        return (
            f"Dạ em gửi anh chị món quà đã xin trong nhóm ạ:\n"
            f"{gift.title.strip()}\n"
            "File em vừa gửi ở trên, anh chị bấm vào là mở xem được luôn ạ. Chỗ nào chưa "
            f"rõ thì cứ nhắn em.\n— {intro}"
        )
    return (
        f"Dạ em gửi anh chị món quà đã xin trong nhóm ạ:\n"
        f"{gift.title.strip()}\n{gift.file_url}\n"
        "Anh chị mở bằng link này là xem được ngay. Chỗ nào chưa rõ thì nhắn em, "
        f"em hướng dẫn ạ.\n— {intro}"
    )


def closing_text(intro: str) -> str:
    """Câu chốt sau lời cảm ơn, trước khi khép lại cuộc trò chuyện riêng.

    Anh Sơn 16/12/2026: thả tim, nói một câu là em luôn sẵn lòng hỗ trợ, rồi kết thúc - trừ
    khi khách hỏi sang tư vấn, khóa học, phần mềm hay giải pháp AI thì tư vấn tiếp.
    """
    return (
        "Dạ em cảm ơn anh chị ạ. Em luôn ở đây, cần thêm tài liệu hay cần hỗ trợ gì về AI "
        f"thì anh chị cứ nhắn em một tiếng, em lo ngay ạ.\n— {intro}"
    )
