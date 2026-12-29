/* Trợ lý Zalo AI admin UI — Giải thích thuật ngữ (V6.0 GĐ4): every word of the app in plain
 * Vietnamese, searchable. Classic script (no build step): top-level names are shared. */
"use strict";

// [term, also known as (shown smaller), plain explanation]
const GLOSSARY = [
  ["Kênh Zalo", "kênh", "Một tài khoản Zalo đã nối vào trợ lý. Mỗi kênh có hộp tin riêng; bạn có thể nối nhiều kênh."],
  ["Zalo cá nhân", "", "Tài khoản Zalo bình thường trên điện thoại. Nối bằng cách quét mã QR. Zalo không chính thức cho phép cách này nên có rủi ro bị hạn chế; trợ lý chỉ trả lời người nhắn trước và có giới hạn tốc độ."],
  ["Zalo OA", "Official Account", "Trang Zalo của doanh nghiệp (có dấu tích). Dùng kết nối chính thức của Zalo, ít rủi ro nhất."],
  ["Zalo Bot", "", "Tài khoản bot tạo trên nền tảng Zalo Bot. Kết nối chính thức, hợp cho trả lời tự động đơn giản."],
  ["Bộ kết nối Zalo cá nhân", "", "Phần mềm chạy trên máy chủ giữ phiên đăng nhập của các tài khoản Zalo cá nhân. Nếu nó dừng, mọi kênh Zalo cá nhân không nhận được tin."],
  ["Phiên đăng nhập", "", "Trạng thái “đang đăng nhập” của tài khoản Zalo trên máy chủ. Mất phiên thì phải quét lại mã QR."],
  ["Quét lại mã QR", "", "Mở Zalo trên điện thoại › biểu tượng QR › quét mã hiện trên trang Kết nối để đăng nhập lại kênh."],
  ["Tự động gửi", "", "Trợ lý tự trả lời khách, trừ những tin cần bạn duyệt theo quy tắc."],
  ["Soạn sẵn, chủ tự gửi", "", "Trợ lý chỉ soạn câu trả lời; bạn tự sao chép và gửi trong Zalo."],
  ["Tắt AI (trên một kênh)", "", "Trợ lý không làm gì trên kênh đó: không trả lời, không soạn nháp, không lên tiếng trong nhóm. Tin nhắn vẫn được nhận và lưu. Chỉ chủ tài khoản bật lại được."],
  ["Tin chờ duyệt", "duyệt", "Câu trả lời trợ lý đã soạn nhưng chờ bạn bấm Gửi, Sửa hoặc Từ chối (ví dụ khi khách hỏi chốt giá)."],
  ["Khách cần người xử lý", "chuyển người", "Khách muốn gặp người thật hoặc trợ lý không chắc chắn. Trợ lý dừng lại và chờ bạn trả lời."],
  ["Tiếp quản", "", "Bạn tự nhắn với khách; trợ lý im lặng trong cuộc trò chuyện đó cho tới khi bạn trả lại (hoặc sau 30 phút)."],
  ["Dừng khẩn cấp", "", "Công tắc tắt ngay mọi tin trợ lý tự gửi trên tất cả các kênh. Bật lại bất cứ lúc nào."],
  ["Bị hạn chế / Tự dừng", "", "Zalo có dấu hiệu chặn tài khoản (bị đăng xuất, bị báo spam...). Trợ lý tự dừng kênh để bảo vệ tài khoản; bạn kiểm tra rồi bật lại."],
  ["Khách tiềm năng nóng", "lead nóng, hot lead", "Khách nhắn những câu như “cần gấp”, “muốn đặt”, “muốn mua”. Nên liên hệ ngay."],
  ["Khách tiềm năng", "lead", "Người có nhu cầu mua hoặc dùng dịch vụ, thường đã để lại số điện thoại."],
  ["Phần mềm quản lý khách (CRS)", "", "Hệ thống quản lý khách hàng của bạn (ví dụ aitangtoc.com). Trợ lý có thể đẩy khách tiềm năng sang đó."],
  ["Liên hệ", "", "Một người đã nhắn với kênh Zalo của bạn."],
  ["Đồng ý liên hệ", "", "Khách đã đồng ý cho bạn chủ động nhắn. Trợ lý chỉ nhắn trước cho khách có đồng ý."],
  ["Quy tắc trả lời", "", "Các điều kiện quyết định trợ lý tự trả lời, chờ duyệt hay không trả lời (theo chủ đề, nhóm khách...)."],
  ["Kiến thức riêng", "", "Những điều trợ lý cần biết về bạn: dịch vụ, giờ mở cửa, khung giá, câu hay hỏi. Viết càng rõ trợ lý trả lời càng đúng."],
  ["Mẫu theo ngành", "", "Bộ câu chào, giọng điệu, lĩnh vực tư vấn soạn sẵn cho Đào tạo, Spa/Làm đẹp, Bất động sản. Chỉ điền ô còn trống."],
  ["Nhóm Zalo", "", "Nhóm chat Zalo mà trợ lý được phép đọc và soạn trả lời. Mặc định tắt từng nhóm."],
  ["Gói dịch vụ", "Base, Pro, Enterprise", "Mức sử dụng bạn đăng ký. Mỗi gói có hạn mức số kênh, người dùng, liên hệ và nhóm."],
  ["Hạn mức", "", "Số tối đa bạn được dùng trong gói. Khi dùng tới 80%, trang sẽ nhắc nâng cấp."],
  ["Sao lưu", "", "Bản chép toàn bộ dữ liệu để khôi phục khi máy chủ gặp sự cố."],
  ["Máy dự phòng", "", "Máy thứ hai sẵn sàng thay máy chính khi máy chính ngừng phục vụ."],
  ["Cảnh báo khẩn", "", "Tin báo ngay cho bạn (qua Zalo và trình duyệt) khi khách cần người, kênh ngừng hoạt động hoặc có khách nóng."],
  ["Dữ liệu demo", "", "Dữ liệu mẫu để chạy thử, luôn tách riêng khỏi dữ liệu khách thật."],
  ["Nhật ký hệ thống", "", "Lịch sử ai đã làm gì, lúc nào, để kiểm tra lại khi cần."],
  ["KPI", "", "Các con số đo hiệu quả trợ lý theo tuần: tỉ lệ trả lời, khách nóng, thời gian phản hồi..."],
];

function viewGlossary(q) {
  current = null;
  const search = h("input", { type: "search", id: "glossary-search", placeholder: "Tìm thuật ngữ, ví dụ: QR, lead, duyệt", value: q ? decodeURIComponent(q) : "", "aria-label": "Tìm thuật ngữ" });
  const list = h("div", { class: "list", id: "glossary-list" });
  const fold = (s) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/đ/g, "d").replace(/Đ/g, "D").toLowerCase();
  const draw = () => {
    const needle = fold(search.value.trim());
    const rows = GLOSSARY.filter(([t, aka, text]) => !needle || fold(t + " " + aka + " " + text).includes(needle));
    list.replaceChildren(...(rows.length ? rows.map(([t, aka, text]) => h("div", { class: "list-item glossary-item" },
      h("div", {}, h("strong", { text: t }), aka ? h("span", { class: "muted small", text: "  (" + aka + ")" }) : null),
      h("p", { class: "small", text: text })))
      : [empty("Không tìm thấy thuật ngữ “" + search.value + "”.")]));
  };
  search.addEventListener("input", debounce(draw, 150));
  draw();
  mount(shell("Giải thích thuật ngữ", h("div", { class: "stack" },
    h("p", { class: "muted small", text: GLOSSARY.length + " thuật ngữ dùng trong " + PRODUCT_NAME + ", giải thích bằng lời thường." }), search, list)));
}
