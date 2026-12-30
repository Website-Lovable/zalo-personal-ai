"""Plain Vietnamese for the machine codes in ``AIReplyLog.reasons`` ("Vì sao?" in the inbox).

A code the table does not know is shown as is, so a new code never hides a reason.
"""

from __future__ import annotations

REASONS = {
    "ok": "Tin bình thường, AI được phép tự trả lời.",
    "default_permission": "Áp dụng quyền trả lời mặc định của tài khoản.",
    "contact_default": "Áp dụng quyền trả lời đã đặt cho người này.",
    "channel_mode": "Người này chưa đặt riêng, nên theo chế độ của kênh Zalo.",
    "group_default": "Áp dụng quyền trả lời của nhóm liên hệ chứa người này.",
    "contact_not_allowed": "Người này đang đặt là không trả lời (hoặc đã rút đồng ý).",
    "emergency_stop": "Đang bật Dừng khẩn cấp, AI không trả lời ai.",
    "free_period_ended": "Đã hết thời gian dùng miễn phí. Mua gói để AI tự trả lời tiếp; bạn "
    "vẫn trả lời được bằng tay.",
    "ai_turn_limit_reached": "Đã dùng hết lượt AI trong gói tháng này. Nâng gói hoặc đợi "
    "sang tháng sau để AI tự trả lời tiếp; bạn vẫn trả lời được bằng tay.",
    "ai_engine_disabled": "Máy chủ đang tắt AI.",
    "tenant_inactive": "Tài khoản đang bị vô hiệu hóa.",
    "channel_not_active": "Kênh Zalo chưa kết nối hoặc đang tạm dừng.",
    "channel_ai_off": "AI đang tắt trên kênh Zalo này.",
    "late:channel_ai_off": "AI vừa được tắt trên kênh Zalo này nên tin chưa gửi đã bỏ.",
    "conversation_not_active": "Hội thoại đã lưu trữ hoặc tạm dừng.",
    "conversation_ai_off": "AI đang tắt cho hội thoại này.",
    "human_takeover": "Có người đang tiếp quản hội thoại, AI im lặng.",
    "handoff_requested": "Khách muốn gặp người thật, chuyển cho bạn.",
    "handoff_style": "Chế độ chuyển duyệt “Thận trọng”: AI để bạn quyết.",
    "model_needs_human": "AI thấy việc này cần bạn quyết định.",
    "low_confidence": "AI chưa đủ chắc chắn nên chờ bạn duyệt.",
    "model_refused": "Mô hình AI từ chối trả lời nội dung này.",
    "nothing_to_answer": "Không có gì cần trả lời.",
    "no_inbound_message": "Hội thoại chưa có tin nhắn đến.",
    "superseded": "Khách nhắn tiếp tin mới, AI trả lời gộp ở tin sau.",
    "late:superseded": "Khách nhắn tiếp tin mới, AI trả lời gộp ở tin sau.",
    "internal_error": "Lỗi hệ thống khi soạn trả lời.",
    "llm_error": "Không gọi được mô hình AI.",
    "send_failed": "Zalo không nhận tin gửi đi.",
    "human_delay": "Gửi trễ vài giây như người thật gõ.",
    "consult_delay_cap": "Khách đang tư vấn: rút ngắn thời gian chờ để không mất khách.",
    "reaction_only": "Chỉ thả cảm xúc, không cần nhắn chữ.",
    "sticker": "Gửi kèm một sticker.",
    "image": "Gửi kèm một ảnh do AI thiết kế.",
    "design_with_photo": "Thiết kế dùng ảnh thật khách gửi.",
    "song": "Gửi kèm bài hát do AI sáng tác.",
    "video_watched": "AI đã xem video khách gửi.",
    "video_unseen": "AI không mở được video.",
    "video_heart": "Không xem được video nên thả tim.",
    "gift_thanks_closed": "Khách cảm ơn sau khi nhận quà: thả tim và chốt một câu.",
    "web_search": "AI đã tra cứu trên mạng trước khi trả lời.",
    "web_search_cached": "AI dùng kết quả tra cứu đã lưu gần đây.",
    "web_search_failed": "Tra cứu trên mạng không ra kết quả.",
    "stt": "Đã chuyển tin thoại thành chữ.",
    "model_fast": "Câu hỏi đơn giản, AI trả lời nhanh.",
}

PREFIXES = {
    "sensitive": "Có nội dung nhạy cảm ({}), cần bạn duyệt.",
    "price_range": "Hỏi về {}: AI trả lời theo khung giá trong hồ sơ.",
    "output": "Câu trả lời có điểm cần kiểm tra ({}).",
    "non_text": "Khách gửi loại tin {}.",
    "rule": "Khớp một quy tắc trả lời của bạn.",
    "model_main": "AI đọc kỹ rồi mới trả lời vì câu hỏi cần cân nhắc.",
    "poem": "Kiểm tra thơ: {}.",
    "format": "Chỉnh định dạng tin: {}.",
}

# Internal topic codes in words a shop owner uses (same wording as L.sensitive_topic in core.js).
TOPICS = {
    "gia": "giá",
    "gia_chot": "chốt giá, giảm giá",
    "hop_dong": "hợp đồng, cam kết",
    "tien": "tiền, thanh toán",
}

DECISIONS = {
    "auto_reply": "Tự trả lời",
    "need_approval": "Chờ duyệt",
    "escalate": "Chuyển người xử lý",
    "do_not_reply": "Không trả lời",
}


def reason_text(code: str) -> str:
    code = str(code or "")
    if code in REASONS:
        return REASONS[code]
    head, sep, rest = code.partition(":")
    if sep and head in PREFIXES:
        return PREFIXES[head].format(TOPICS.get(rest, rest))
    return code


def reasons_text(codes) -> list[str]:
    seen, out = set(), []
    for code in codes or []:
        text = reason_text(code)
        if text not in seen:
            seen.add(text)
            out.append(text)
    return out
