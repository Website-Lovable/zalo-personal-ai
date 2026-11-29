# Quy chế Zalo AI Assistant v3 (27/11/2026) — đối chiếu với mã nguồn

Nguồn: tài liệu "Quy chế Zalo Assistant.docx" do GĐ gửi ngày 29/11/2026, là quy tắc trả lời mới nhất.
Áp dụng qua `AIControl.handoff_style = "natural"` (mặc định). `"strict"` giữ nguyên cách cũ, dùng làm công tắc quay lại.

| Quy chế v3 | Cách áp dụng |
|---|---|
| Mặc định TỰ GỬI, không im lặng, luôn kết bằng câu hỏi mở, không bịa số liệu/lịch hẹn | Prompt `_NATURAL_RULES` (`apps/ai_engine/prompt.py`) |
| Chào hỏi, chuyện phiếm, người nhà, cảm ơn/chúc mừng/chia buồn, hỏi rảnh/ở nhà, lời mời: tự gửi, hỏi ngược, không chốt giờ/địa điểm | Prompt |
| Hỏi giá: trả lời theo khung giá | Câu hỏi giá thường không còn bắt duyệt (`PRICE_RANGE_TOPICS`). Câu trả lời chỉ được nêu số tiền có trong "Kiến thức riêng" của chủ; nếu có số tiền khác thì chuyển duyệt (`output:money_amount`) |
| Ảnh, sticker, voice: xác nhận đã nhận rồi hỏi lại | Không còn tự chuyển người xử lý (`non_text`) |
| HỎI CHỦ: chốt giá/giảm giá, cam kết giao hàng/hoàn tiền/bảo hành, nhận/từ chối việc, thông tin cá nhân nhạy cảm, gặp trực tiếp/gọi ngay, khách bực bội/khẩn cấp | Mô hình đặt `needs_human` kèm `handoff_reason`. Từ khoá `gia_chot` và câu đòi gặp người (`HANDOFF_PHRASES`) luôn chuyển duyệt |
| CHẶN: chuyển khoản, OTP, thanh toán; hợp đồng, biên bản, uỷ quyền; thông tin bịa | Chủ đề `tien` và `hop_dong` luôn chuyển duyệt; không bao giờ tự gửi |
| Xưng hô theo quan hệ, emoji vừa phải, trả lời 24/7 | Prompt. Khung giờ gửi cấu hình theo từng máy |
| Bị hỏi "có phải bot": nói chủ đang bận nên nhờ trợ lý trả lời trước; hỏi lần 2 mới nói rõ là trợ lý AI | Prompt (khi bật "disclose_ai_when_asked") |
| Lead nóng | `safety.HOT_LEAD_PHRASES`, `Conversation.is_hot_lead` |
| Học từ bản nháp chủ sửa | `apps/ai_engine/learning.py` |
| Gộp nhiều tin liên tiếp | Có độ trễ giống người thật và bỏ bản trả lời đã cũ (`late:superseded`) |

## Sửa 29/11 (lời mời xem phim bị giữ lại)
- Lời mời, hẹn đi chơi (kể cả có giờ cụ thể như "tối nay") được nêu rõ trong prompt là việc AI tự trả lời: không nhận lời, không từ chối, hỏi ngược. Prompt có thêm ví dụ của mục 10.
- Lý do `commitment` đổi thành `business_commitment` (giao hàng, hoàn tiền, bảo hành cho khách).
- Với liên hệ không phải khách hàng hoặc đối tác (gia đình, bạn bè, chưa phân loại), đề nghị chuyển người xử lý vì lý do kinh doanh (`final_price`, `business_commitment`, `accept_work`) bị bỏ qua và ghi `ignored_handoff:*`. Từ khoá về giá, thanh toán và pháp lý vẫn chặn như cũ.
- AI không được tự nêu nơi ở, lịch hay việc của chủ hoặc người nhắn nếu thông tin đó không có trong hồ sơ, bộ nhớ hoặc hội thoại.

## Chưa làm (cần GĐ quyết riêng)
- Follow-up tự động sau 2-4 giờ và 24 giờ (mục 6). Với Zalo cá nhân, việc này trái quy tắc "chỉ trả lời người nhắn trước, không chủ động gửi" (CLAUDE.md #2). Cần thiết kế riêng: chỉ áp dụng cho khách đã nhắn trước, tối đa 2 tin, không áp dụng cho gia đình hay bạn bè, có giới hạn tốc độ.
- Lead nóng: thông báo đẩy tức thì, trả lời trong 15 giây.
- Hồ sơ chủ chưa có ô riêng cho bảng giá khung, nỗi đau khách, case study, USP và FAQ. Hiện nhập chung vào "Kiến thức riêng AI cần biết".
