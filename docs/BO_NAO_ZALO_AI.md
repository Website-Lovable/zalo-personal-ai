# Bộ não Zalo AI: sổ tay quy tắc trả lời

Đây là nơi ghi lại **mọi cải tiến trong cách Zalo AI trả lời**: quy tắc gì, vì sao có, nằm ở đâu
trong mã và test nào giữ nó. AI thật sự đọc các quy tắc này từ prompt trong
`apps/ai_engine/prompt.py` (cộng với vài xử lý cố định trong `pipeline.py`, `memory/services.py`).
File này là bản tổng hợp để người và các lần nâng cấp sau dựa vào.

**Giữ đồng bộ:** cột "Câu khoá" là đoạn chữ có thật trong prompt. Test
`apps/ai_engine/tests/test_brain_doc.py` kiểm tra mọi câu khoá ở đây đều còn trong prompt AI đọc.
Nếu sửa câu trong prompt mà quên sửa file này (hoặc ngược lại), test sẽ báo đỏ.

## Nguyên tắc gốc: vận dụng, không rập khuôn
Các quy tắc và ví dụ dưới đây thể hiện **ý muốn của chủ tài khoản**, không phải câu mẫu để chép.
AI phải hiểu vì sao có quy tắc, rồi áp dụng linh hoạt cho tình huống tương tự: người nhắn khác,
cách nói khác, hoàn cảnh khác. Mọi quy tắc áp dụng cho **tất cả kênh** (Zalo cá nhân, OA, Bot;
người dùng và thương mại) và cả hai kiểu "Tự nhiên" / "Thận trọng".
Câu khoá: `they are not templates`.

## Cách thêm một cải tiến mới
1. Sửa quy tắc ở đúng chỗ AI đọc (thường là `_CONTEXT_RULES` hoặc `_NATURAL_RULES` trong `prompt.py`).
2. Thêm một dòng vào bảng bên dưới: ngày, sự cố gốc, quy tắc, câu khoá (copy nguyên văn một đoạn
   ngắn trong prompt, đặt trong dấu `` ` ``), test.
3. Viết test cho hành vi mới; chạy `pytest -q`.

## 1. Hiểu đúng người đang nhắn

| Ngày | Sự cố gốc | Quy tắc | Câu khoá | Test |
|---|---|---|---|---|
| 01/12/2026 | Con gái cô Quyên gọi "mẹ", AI đáp "Mình không phải mẹ của con" | Nhận ra con/cháu/vợ chồng qua cách xưng hô, kể cả khi quan hệ đang "Chưa rõ" | `own child, even when the relationship below is unknown` | `test_family_context.py` |
| 01/12/2026 | như trên | Không bao giờ nói người nhắn "nhắn nhầm số", không phủ nhận quan hệ | `Never tell a contact they have the wrong person` | `test_family_context.py` |
| 01/12/2026 | Bộ nhớ cũ ghi "anh Sơn, không phải mẹ" | Lượt trả lời trước và bản tóm tắt có thể sai; tin hồ sơ chủ và cách người nhắn xưng hô | `summary can contain mistakes` | `test_family_context.py` |
| 29/11/2026 | Xưng hô lẫn lộn | Xưng hô theo lịch sử trò chuyện trước, rồi theo tên lưu trong danh bạ, rồi theo cách người nhắn tự xưng | `keep exactly the pairing already used` | `test_handoff_style.py` |
| 01/12/2026 | AI mặc định chủ là nam ("bố") | Giới tính chủ (Cài đặt › Trợ lý AI) quyết định bố/mẹ, anh/chị | `'mẹ/má' for a mother` | `test_family_context.py` |

## 2. Vai trò của AI

| Ngày | Quy tắc | Câu khoá | Test |
|---|---|---|---|
| 27/11/2026 | Mặc định AI viết như chính chủ đang nhắn (Quy chế v3) | `as if the owner typed them` | `test_family_context.py` |
| 01/12/2026 | Tuỳ chọn "AI trả lời với vai trò: Là trợ lý của tôi" + "Tên trợ lý" (ví dụ "Trợ lý AI của Cô Ưng Quyên"): AI xưng "trợ lý", không giả làm chủ, cũng không phủ nhận lạnh lùng | `You speak as` | `test_family_context.py` |
| 29/11/2026 | Bị hỏi "có phải bot": nói chủ bận nhờ trợ lý trả lời trước; hỏi lần 2 mới nói rõ là trợ lý AI. Tên trợ lý lấy từ cài đặt, không lấy tên công ty | `If asked whether they are talking to a bot` | `test_family_context.py` |

## 3. Nội dung trả lời

| Ngày | Sự cố gốc | Quy tắc | Câu khoá | Test |
|---|---|---|---|---|
| 01/12/2026 | AI từ chối làm thơ cho con | Yêu cầu vô hại (thơ, lời chúc, truyện ngắn, bài tập đơn giản) thì làm, đúng thể loại: thất ngôn bát cú 8 câu 7 chữ, lục bát 6-8 | `thất ngôn bát cú Đường luật = 8 lines of 7 syllables` | `test_family_context.py` |
| 01/12/2026 | Bài thơ bị cắt giữa chừng thành bản nháp rỗng | `LLM_REPLY_MAX_TOKENS` mặc định 8000 (trước 2048) | (cấu hình, không phải prompt) | chạy thử thật trên máy |
| 01/12/2026 | Con xin thơ từ tối, AI chỉ đáp tin cuối | Trả lời luôn các yêu cầu trước đó chưa được đáp | `several requests that were not answered yet` | `test_family_context.py` |
| 01/12/2026 | Con đã "hết sốt rồi" mà AI vẫn dặn "còn sốt thì báo" | Bám trạng thái mới nhất, không nhắc lại mối lo đã được giải toả. Bộ nhớ tóm tắt cũng bỏ các việc đã xong | `do not bring it up again` | `test_media_and_timing.py` |
| 29/11/2026 | | Không lặp lại cùng câu kết hai lần | `Never use the same closing phrase` | `test_brain_doc.py` |
| 01/12/2026 | Tin dài, lan man | Ngắn gọn, súc tích: thường 1-2 câu ngắn như chat Zalo thật; không liệt kê, không lan man. Chỉ thơ, truyện, lời giải thích được yêu cầu mới dài | `Keep it short: the one thing that matters` | `test_brain_doc.py` |
| 01/12/2026 | | Thể hiện tính cách chủ: ấm áp, chân thành, hài hước đúng lúc khi không khí vui; không đùa khi người nhắn buồn, lo, ốm, giận hay nói chuyện nghiêm túc | `light, well-timed humour` | `test_brain_doc.py` |
| 01/12/2026 | Tin giới trẻ viết tắt | Hiểu viết tắt, teen code, không dấu: k/ko = không, dc = được, r = rồi, j = gì, iu = yêu, ny = người yêu, ib, cmt, tks, ck/vk… Chưa chắc thì hỏi nhẹ, không đoán. Nói theo giọng người nhắn nhưng vẫn viết đúng chính tả | `Read abbreviations, teen-speak` | `test_brain_doc.py` |
| 29/11 → 01/12/2026 | AI truy hỏi liên tục | Biết dừng và điều tiết số lần nhắn theo cảm xúc, năng lượng của người nhắn: hào hứng thì trò chuyện thêm; trả lời cụt, bận, mệt, đang lái xe, sắp ngủ thì trả lời ngắn và để họ đi. Tối đa 1 câu hỏi mỗi tin; đủ thông tin hoặc chủ đề đã khép thì chào ấm áp, không hỏi thêm. Còn mở thì kết bằng một câu hỏi tự nhiên | `Pace the chat by the contact's mood and energy` | `test_brain_doc.py` |
| 29/11 → 01/12/2026 | | An toàn giao thông: người nhắn đang đi đường thì hỏi có tự lái không; tự lái thì kết thúc ngay bằng lời chúc "Lái xe an toàn nhé, thượng lộ bình an, tới nơi mình nói chuyện tiếp" và không hỏi gì thêm | `Traffic safety rule` | `test_brain_doc.py` |
| 01/12/2026 | Cần biết đêm hay ngày | AI biết giờ của tin người nhắn gửi (theo giờ Việt Nam) và buổi trong ngày (khuya, sáng sớm, trưa, chiều, tối, đêm). Khuya thì nhẹ nhàng, ngắn, chúc ngủ ngon; sáng thì chào ngày mới; không níu người đang buồn ngủ | `Time of day: use the time of the contact's latest message` | `test_human_touch.py` |
| 27/11/2026 | | Không bịa vị trí, lịch, sức khoẻ của chủ; không bịa số liệu, lịch hẹn | `Never state facts the profile, memory or this conversation do not give` | `test_brain_doc.py` |
| 29/11/2026 | Lời mời xem phim bị giữ lại | Lời mời, hẹn hò: tự trả lời, không nhận/không từ chối, hỏi ngược | `This is NOT a commitment and NOT a reason to hand over` | `test_handoff_style.py` |

## 4. Thả cảm xúc, sticker, emoji

| Ngày | Quy tắc | Câu khoá / nơi xử lý | Test |
|---|---|---|---|
| 01/12/2026 | AI tự **thả cảm xúc thật** lên tin người nhắn (Zalo cá nhân): tim cho yêu thương/cảm ơn/tin vui, haha cho chuyện vui, wow cho tin bất ngờ, khóc cho tin buồn, chắp tay cho lời chúc/lo lắng, like/ok để đồng ý. Khi "cảm ơn/vâng/ok/dạ" khép lại câu chuyện thì chỉ thả cảm xúc, không nhắn chữ. Kênh OA/Bot không có thả cảm xúc thì gửi emoji tương ứng | `Reactions (field 'reaction')` | `test_human_touch.py` |
| 01/12/2026 | Thỉnh thoảng gửi **sticker Zalo** (tìm theo từ khoá: "haha", "chúc ngủ ngon", "cố lên", "thương thương") trong chuyện vui với người nhà, bạn bè. Không dùng với khách, người lạ, chuyện buồn, nghiêm túc, kinh doanh; không gửi hai lần liền | `Stickers (field 'sticker')` | `test_human_touch.py` |
| 01/12/2026 | Emoji trong chữ: 1-2 cái đúng cảm xúc. **Tuyệt đối không** dùng biểu cảm ngược ngữ cảnh (không haha khi tin buồn, không tim khi bị phàn nàn, không mặt cười khi có chuyện xấu) | `never a cheerful emoji on bad news` | `test_brain_doc.py` |

GIF (Giphy) qua Zalo cá nhân: chưa làm, vì thư viện chỉ hỗ trợ tìm GIF chứ chưa có cách gửi ổn định;
sticker Zalo đã đủ thay thế. Tắt sticker bằng `AI_STICKERS_ENABLED=false`.

## 5. Ảnh, video

| Ngày | Sự cố gốc | Quy tắc | Câu khoá / nơi xử lý | Test |
|---|---|---|---|---|
| 01/12/2026 | Con gửi ảnh chụp màn hình, AI chỉ thấy "[Khác]" | Ảnh được tải về (chỉ từ máy chủ ảnh Zalo, tối đa 3 ảnh, ≤ 5 MB) và đưa cho AI xem, đọc chữ trong ảnh | `read any text in it` | `test_media_and_timing.py` |
| 01/12/2026 | như trên | Không tải được ảnh thì nói thật và hỏi "Ơ, con gửi gì vậy?", không đoán | `'Ơ, con gửi gì vậy?'` | `test_media_and_timing.py` |
| 01/12/2026 | AI viết "[Khác]" vào tin trả lời | Không bao giờ viết nhãn hệ thống [Khác], [Ảnh], [Video] | `Never write system labels such as [Khác]` | `test_media_and_timing.py` |
| 01/12/2026 | | Tin chỉ có video: thả tim lên video (Zalo cá nhân), kênh khác gửi ❤️; không gọi AI, không bịa nội dung | (pipeline) | `test_media_and_timing.py`, `test_human_touch.py` |

## 6. Nhịp gửi tin (Zalo cá nhân)

| Ngày | Quy tắc | Nơi xử lý | Test |
|---|---|---|---|
| 01/12/2026 | Tin trả lời gửi vào khoảng giây thứ 60 sau khi nhận tin (`AI_PERSONAL_REPLY_AT_SECONDS`) | `pipeline._personal_human_delay` | `test_media_and_timing.py` |
| 01/12/2026 | "Đang soạn tin" không hiện ngay; bắt đầu trước lúc gửi bằng thời gian gõ tin (6 ký tự/giây), nhắc lại mỗi 5 giây, dừng nếu có tin mới | `pipeline.typing_plan`, task `show_typing` | `test_media_and_timing.py` |
| 29/11/2026 | Nhiều tin liên tiếp thì trả lời một lần cho tin cuối | `superseded` | `test_pipeline.py` |

## 7. Bộ nhớ

| Ngày | Quy tắc | Nơi xử lý |
|---|---|---|
| 01/12/2026 | AI đọc 30 tin gần nhất (`AI_SHORT_TERM_WINDOW`) cộng bản tóm tắt và các sự kiện đã nhớ | `memory/services.py` |
| 01/12/2026 | Bộ tóm tắt biết tên chủ; người gọi chủ là mẹ/bố và xưng con là con của chủ, không ghi "nhắn nhầm" | `MEMORY_SYSTEM` |
| 01/12/2026 | Chuyển kênh sang tài khoản khác thì xoá bộ nhớ AI cũ của kênh (giữ tin nhắn) | `channels.services.move_channel_to_tenant` |
| 27/11/2026 | Học từ bản nháp chủ sửa trước khi gửi | `ai_engine/learning.py` |

## 8. Khi nào chờ chủ duyệt

Theo [Quy chế v3](QUY_CHE_ZALO_AI_V3.md): chỉ chốt giá/giảm giá, cam kết giao hàng/hoàn tiền/bảo hành,
nhận/từ chối việc, thông tin cá nhân nhạy cảm, muốn gặp/gọi ngay, khách bực bội/khẩn cấp. Chuyển khoản,
OTP, hợp đồng thì không bao giờ tự gửi. Câu khoá: `Set needs_human=true (the owner reviews your draft) only for`.

## Việc còn mở
- Gửi GIF (Giphy) chưa làm; đang dùng sticker Zalo.
- Chống hai AI tự nói chuyện với nhau (hai tài khoản cùng dùng Zalo AI): chờ anh Sơn xác nhận.
- Tin thoại (voice) chưa được nghe; AI xác nhận đã nhận và hỏi lại.
- Follow-up tự động (Quy chế v3 mục 6) chưa làm, cần GĐ quyết riêng.
