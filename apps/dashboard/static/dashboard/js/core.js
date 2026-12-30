/* Trợ lý Zalo AI admin UI — Shared core: labels, DOM helpers, API client, real-time events, page shell.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

// The product name, as every screen of the app spells it (server: settings.PRODUCT_NAME).
const PRODUCT_NAME = "Zalova";

const L = {
  channel_type: { zalo_oa: "Zalo OA", zalo_bot: "Zalo Bot", zalo_personal: "Zalo cá nhân" },
  channel_status: { active: "Hoạt động", paused: "Tạm dừng", restricted: "Bị hạn chế", disconnected: "Chưa kết nối" },
  mode: { auto: "Tự động gửi", assist: "Soạn sẵn, chủ tự gửi", off: "Tắt AI" },
  reply_permission: { follow_channel: "Theo chế độ kênh", auto_reply: "Tự động trả lời", need_approval: "Cần duyệt", do_not_reply: "Không trả lời" },
  // A group always says something itself: it has no "follow the channel".
  group_permission: { auto_reply: "Tự động trả lời", need_approval: "Cần duyệt", do_not_reply: "Không trả lời" },
  consent: { unknown: "Chưa rõ", granted: "Đồng ý liên hệ", withdrawn: "Đã rút đồng ý" },
  consent_source: { "": "—", zalo_inbound: "Khách chủ động nhắn", crs: "Đồng bộ từ phần mềm quản lý khách", form: "Biểu mẫu đăng ký", manual: "Nhập tay (có bằng chứng)" },
  relationship: { family: "Gia đình", friend: "Bạn bè", colleague: "Đồng nghiệp", customer: "Khách hàng", partner: "Đối tác", acquaintance: "Người quen", unknown: "Chưa rõ" },
  segment: { b2b: "B2B", b2c: "B2C", unknown: "Chưa rõ" },
  approval_status: { pending: "Chờ duyệt", approved: "Đã duyệt", rejected: "Từ chối", modified: "Duyệt có sửa", expired: "Hết hạn" },
  approval_source: { inbound_reply: "Trả lời tin đến", aiva_outreach: "Tin chăm sóc từ Sales AI" },
  message_type: { text: "Tin chữ", image: "[Ảnh]", file: "[Tệp]", sticker: "[Sticker]", location: "[Vị trí]", audio: "[Tin thoại]", video: "[Video]", other: "[Tin khác]" },
  approval_kind: { draft: "Bản nháp", escalation: "Cần người xử lý" },
  rule_action: { auto_reply: "Tự động trả lời", need_approval: "Cần duyệt", do_not_reply: "Không trả lời", escalate: "Chuyển cấp trên" },
  role: { owner: "Chủ tài khoản", admin: "Quản trị", team_lead: "Trưởng nhóm", staff: "Nhân viên", viewer: "Chỉ xem" },
  group_status: { off: "Chưa bật", active: "Đang chạy", paused: "Tạm dừng", removed: "Bị mời ra khỏi nhóm" },
  draft_status: { pending: "Chờ duyệt", approved: "Đã duyệt", sent: "Đã gửi", rejected: "Từ chối", expired: "Hết hạn" },
  outcome: { sent: "Đã tự gửi", queued_for_owner: "Chờ chủ gửi", retry_scheduled: "Chờ gửi lại", need_approval: "Chờ duyệt", escalated: "Chuyển người", not_replied: "Không trả lời", skipped: "Bỏ qua", failed: "Lỗi" },
  outbox: { pending: "Chờ gửi", sent: "Đã gửi", failed: "Lỗi, sẽ thử lại", dead: "Bỏ (quá số lần thử)" },
  emoji: { never: "Không dùng", rarely: "Hiếm khi", sometimes: "Thỉnh thoảng", often: "Thường xuyên" },
  owner_gender: { "": "Chưa chọn", male: "Nam", female: "Nữ" },
  speak_as: { owner: "Như chính tôi đang nhắn", assistant: "Là trợ lý của tôi (ví dụ: \"trợ lý của mẹ đây con\")", consultant: "Trợ lý tư vấn khách (ví dụ: \"Tôi là AI - Trợ lý Thầy Sơn\")" },
  channel_speak_as: { "": "Theo Cài đặt › Trợ lý AI", owner: "Như chính tôi đang nhắn", assistant: "Là trợ lý của tôi", consultant: "Trợ lý tư vấn khách (xưng tên trợ lý)" },
  handoff_style: { natural: "Tự nhiên: AI tự gửi, chỉ chờ bạn duyệt những việc trong danh sách \"Hỏi chủ\"", strict: "Thận trọng: chờ bạn duyệt mỗi khi AI thấy nên hỏi chủ" },
  handoff: { asks_for_person: "Khách muốn gặp / gọi ngay", upset: "Khách bực bội", urgent: "Việc khẩn cấp", final_price: "Chốt giá / giảm giá", business_commitment: "Cam kết giao hàng / hoàn tiền / bảo hành", accept_work: "Nhận / từ chối việc", personal_data: "Thông tin cá nhân nhạy cảm", payment_or_legal: "Thanh toán / pháp lý", other: "Khác" },
  llm_error: { billing: "Hết tiền API Claude", auth: "Khóa API Claude sai", model: "Sai tên mô hình AI", bad_request: "AI từ chối yêu cầu", rate_limit: "AI quá tải (giới hạn)", overloaded: "AI quá tải", connection: "Mất kết nối tới AI", other: "Lỗi gọi AI" },
  // "Kết nối AI riêng của khách" (28/12/2026): khóa thật từ trang nhà cung cấp, KHÔNG phải
  // gói ChatGPT Plus/Claude Pro/Max — billing API luôn tách riêng với gói đó.
  llm_provider: { anthropic: "Anthropic Claude (khóa API riêng)", openai: "OpenAI", openai_compatible: "Cổng tương thích OpenAI (tự nhập địa chỉ)", gemini: "Google Gemini — sắp hỗ trợ", azure_openai: "Azure OpenAI — sắp hỗ trợ", copilot: "GitHub Copilot — sắp hỗ trợ" },
  llm_connect_error: { billing: "Khóa hết tiền/hạn mức", auth: "Sai khóa hoặc khóa bị từ chối", model: "Sai tên model", bad_request: "Thiếu thông tin hoặc yêu cầu sai", rate_limit: "Đang bị giới hạn tốc độ, thử lại sau", overloaded: "Nhà cung cấp đang quá tải, thử lại sau", connection: "Không kết nối được (kiểm tra địa chỉ/mạng)", other: "Không kết nối được" },
  sensitive_topic: { gia: "hỏi giá", gia_chot: "chốt giá / giảm giá", hop_dong: "hợp đồng, cam kết", tien: "tiền, thanh toán" },
  reason: (r) => {
    const map = {
      handoff_requested: "Khách muốn gặp người", low_confidence: "AI chưa chắc chắn", model_needs_human: "AI đề nghị người xử lý",
      llm_error: "Lỗi gọi AI", send_failed: "Gửi thất bại", aiva_outreach: "Sales AI đề xuất", group_default: "Theo nhóm",
      contact_default: "Theo cài đặt liên hệ", channel_mode: "Theo chế độ kênh", nothing_to_answer: "Không có gì để trả lời", model_refused: "AI từ chối trả lời",
    };
    if (map[r]) return map[r];
    // Đợt A: show the topic in words, not the internal code ("gia" -> "hỏi giá").
    if (r.startsWith("sensitive:") || r.startsWith("output:sensitive:")) return "Chủ đề nhạy cảm: " + label("sensitive_topic", r.split(":").pop());
    if (r.startsWith("avoid:")) return "Chủ đề chủ tài khoản dặn tránh";
    if (r.startsWith("llm_error:")) return label("llm_error", r.slice(10));
    if (r.startsWith("llm_retried:")) return "Đã thử gọi AI lại " + r.slice(12) + " lần";
    if (r.startsWith("rule:")) return "Quy tắc #" + r.split(":")[1];
    if (r.startsWith("handoff:")) return "Lý do: " + label("handoff", r.slice(8));
    if (r.startsWith("ignored_handoff:")) return "Bỏ qua đề nghị chuyển: " + label("handoff", r.slice(16));
    if (r.startsWith("price_range:")) return "Hỏi giá (trả lời theo khung giá)";
    if (r === "output:money_amount") return "Có số tiền ngoài khung giá";
    if (r.startsWith("rate_limited")) return "Vượt giới hạn tốc độ";
    if (r.startsWith("non_text")) return "Tin không phải văn bản";
    return r;
  },
};
const label = (group, value) => (L[group] && L[group][value]) || value || "—";

// --- DOM helper -------------------------------------------------------------------
function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    // The CSP forbids style="" attributes; setting it through the DOM object is allowed.
    else if (k === "style") el.style.cssText = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}
const svgNS = "http://www.w3.org/2000/svg";
function s(tag, attrs, ...children) {
  const el = document.createElementNS(svgNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
  for (const c of children) el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return el;
}
const ICONS = {
  home: "M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z",
  check: "M9 16.2l-3.5-3.5L4 14.2l5 5 11-11-1.5-1.5z",
  chat: "M4 4h16a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H8l-4 4V5a1 1 0 0 1 1-1z",
  people: "M16 11a3 3 0 1 0-3-3 3 3 0 0 0 3 3zM8 11a3 3 0 1 0-3-3 3 3 0 0 0 3 3zm0 2c-2.7 0-6 1.3-6 3.5V19h12v-2.5C14 14.3 10.7 13 8 13zm8 0c-.3 0-.6 0-1 .1 1.2.8 2 1.9 2 3.4V19h5v-2.5c0-2.2-3.3-3.5-6-3.5z",
  more: "M6 10a2 2 0 1 0 2 2 2 2 0 0 0-2-2zm6 0a2 2 0 1 0 2 2 2 2 0 0 0-2-2zm6 0a2 2 0 1 0 2 2 2 2 0 0 0-2-2z",
  send: "M2 21l21-9L2 3v7l15 2-15 2z",
  channel: "M4 6h16v2H4zm0 5h16v2H4zm0 5h10v2H4z",
  groups: "M12 11a3.5 3.5 0 1 0-3.5-3.5A3.5 3.5 0 0 0 12 11zm-5 2.5A3.5 3.5 0 1 0 3.5 10 3.5 3.5 0 0 0 7 13.5zm10 0A3.5 3.5 0 1 0 13.5 10 3.5 3.5 0 0 0 17 13.5zM12 13c-2.7 0-8 1.3-8 4v2h16v-2c0-2.7-5.3-4-8-4z",
  chart: "M4 20V10h3v10zm6 0V4h3v16zm6 0v-7h3v7z",
  pulse: "M3 12h4l2-6 4 12 2-6h6v2h-4.6L13 20 9 8l-1 4H3z",
  shield: "M12 2l8 3v6c0 5-3.4 9.4-8 11-4.6-1.6-8-6-8-11V5z",
  phone: "M6.6 10.8a15.1 15.1 0 0 0 6.6 6.6l2.2-2.2a1 1 0 0 1 1-.25 11.4 11.4 0 0 0 3.6.57 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1 11.4 11.4 0 0 0 .57 3.6 1 1 0 0 1-.25 1z",
  image: "M21 19V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2zM8.5 13.5l2.5 3 3.5-4.5 4.5 6H5z",
  search: "M15.5 14h-.8l-.3-.3A6.5 6.5 0 1 0 14 15.5l.3.3v.8l5 5 1.5-1.5zm-6 0A4.5 4.5 0 1 1 14 9.5 4.5 4.5 0 0 1 9.5 14z",
  gear: "M19.4 13a7.5 7.5 0 0 0 0-2l2-1.6-2-3.4-2.4 1a7 7 0 0 0-1.7-1L15 3.5h-4L10.7 6a7 7 0 0 0-1.7 1l-2.4-1-2 3.4L4.6 11a7.5 7.5 0 0 0 0 2l-2 1.6 2 3.4 2.4-1a7 7 0 0 0 1.7 1l.3 2.5h4l.3-2.5a7 7 0 0 0 1.7-1l2.4 1 2-3.4zM12 15.5A3.5 3.5 0 1 1 15.5 12 3.5 3.5 0 0 1 12 15.5z",
  brain: "M12 2a5 5 0 0 0-4.8 3.6A4 4 0 0 0 4 9.5a4 4 0 0 0 1.3 3A5 5 0 0 0 7 17v3a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2v-3a5 5 0 0 0 1.7-4.5 4 4 0 0 0 1.3-3 4 4 0 0 0-3.2-3.9A5 5 0 0 0 12 2z",
  wallet: "M21 7H3a1 1 0 0 0-1 1v10a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a1 1 0 0 0-1-1zm-4 8a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3zM5 5h14a1 1 0 0 1 1 1H4a1 1 0 0 1 1-1z",
  help: "M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2zm0 16a1.5 1.5 0 1 1 1.5-1.5A1.5 1.5 0 0 1 12 18zm1-5.2V14h-2v-2.5a2 2 0 0 1 2-2 1.5 1.5 0 1 0-1.5-1.5H9.5a3.5 3.5 0 1 1 3.5 3.3z",
  eye: "M12 4.5C7 4.5 2.7 7.6 1 12c1.7 4.4 6 7.5 11 7.5s9.3-3.1 11-7.5c-1.7-4.4-6-7.5-11-7.5zm0 12.5a5 5 0 1 1 0-10 5 5 0 0 1 0 10zm0-8a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  eyeOff: "M12 7a5 5 0 0 1 5 5c0 .7-.1 1.4-.4 2l2.9 2.9c1.5-1.3 2.7-3 3.4-4.9-1.7-4.4-6-7.5-11-7.5-1.4 0-2.7.3-4 .7l2.2 2.2c.6-.3 1.2-.4 1.9-.4zM2 4.3l2.3 2.2.4.4A11.8 11.8 0 0 0 1 12c1.7 4.4 6 7.5 11 7.5 1.5 0 3-.3 4.4-.8l.4.4 2.9 2.9 1.3-1.3L3.3 3zm5.5 5.5 1.6 1.5A3 3 0 0 0 9 12a3 3 0 0 0 3 3c.3 0 .5 0 .7-.1l1.6 1.5c-.7.4-1.5.6-2.3.6a5 5 0 0 1-5-5c0-.8.2-1.6.5-2.2z",
};
const icon = (name) => s("svg", { class: "ico", viewBox: "0 0 24 24", "aria-hidden": "true", fill: "currentColor" }, s("path", { d: ICONS[name] }));

const fmtTime = (iso) => {
  if (!iso) return "—";
  const d = new Date(iso);
  const today = new Date();
  const sameDay = d.toDateString() === today.toDateString();
  return sameDay
    ? d.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleString("vi-VN", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
};
const fmtNum = (n) => (n === null || n === undefined ? "—" : Number(n).toLocaleString("vi-VN"));

function toast(message, kind) {
  const el = h("div", { class: "toast" + (kind === "error" ? " error" : ""), text: message });
  document.getElementById("toasts").append(el);
  setTimeout(() => el.remove(), 4000);
}

// --- Auth + API -------------------------------------------------------------------
const store = {
  get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
  set(k, v) { try { v === null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch (e) { /* private mode */ } },
};
// dirty: the user typed into a field on the current page; live events must not redraw it.
// imp: platform staff is looking at one customer's UI ("xem với tư cách khách"), read-only.
const state = { access: null, refresh: store.get("zai.refresh"), me: null, tenant: null, stats: null, ws: null, live: false, dirty: false, imp: null };

class ApiError extends Error {
  constructor(status, data) {
    super(apiMessage(data) || "Lỗi " + status);
    this.status = status;
    this.data = data;
  }
}
// Field names of the API in words, so a form error never starts with "tenant_name: …".
const FIELD_NAME = {
  username: "Tên đăng nhập", password: "Mật khẩu", current_password: "Mật khẩu hiện tại", new_password: "Mật khẩu mới",
  email: "Email", phone: "Số điện thoại", tenant_name: "Tên doanh nghiệp", full_name: "Họ và tên", first_name: "Tên", last_name: "Họ",
  name: "Tên", title: "Tiêu đề", text: "Nội dung", role: "Vai", tier: "Gói", plan: "Gói", accept_terms: "Điều khoản", url: "Đường dẫn",
  bot_token: "Mã kết nối bot", channel: "Kênh Zalo", priority: "Độ ưu tiên", keyword_triggers: "Từ khóa", contact_group: "Nhóm liên hệ",
  time_range_start: "Giờ bắt đầu", time_range_end: "Giờ kết thúc", note: "Ghi chú", industry: "Ngành", months: "Số tháng",
};
const NO_FIELD = new Set(["non_field_errors", "status", "is_active", "settings"]);
function apiMessage(data) {
  if (!data) return "";
  if (typeof data === "string") return data;
  if (data.detail) return typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
  const first = Object.entries(data)[0];
  if (!first) return "";
  const [field, value] = first;
  const text = Array.isArray(value) ? value.map((v) => (typeof v === "object" ? JSON.stringify(v) : v)).join(" ") : typeof value === "object" ? JSON.stringify(value) : String(value);
  return NO_FIELD.has(field) ? text : (FIELD_NAME[field] || field) + ": " + text;
}

async function refreshAccess() {
  if (!state.refresh) return false;
  const res = await fetch("/api/auth/refresh-token/", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh: state.refresh }),
  });
  if (!res.ok) return false;
  const data = await res.json();
  state.access = data.access;
  if (data.refresh) { state.refresh = data.refresh; store.set("zai.refresh", data.refresh); }
  return true;
}

const IMP_EXIT_PATH = "/api/operator/impersonate/exit/";
const IMP_READ_ONLY = "Đang xem với tư cách khách: chế độ chỉ đọc, không gửi tin, không đổi cài đặt, không xóa, không thanh toán.";

async function api(path, opts = {}, retried = false) {
  const method = (opts.method || "GET").toUpperCase();
  // Read-only mode: stop the write here as well, so the button says why without a round trip.
  // The server refuses it too (ImpersonationMiddleware) — this is only the friendlier message.
  if (state.imp && !["GET", "HEAD", "OPTIONS"].includes(method) && path !== IMP_EXIT_PATH) {
    throw new ApiError(403, { detail: IMP_READ_ONLY });
  }
  if (!state.imp && !state.access && state.refresh && !retried) await refreshAccess();
  const headers = { Accept: "application/json" };
  // A FormData body (file upload) goes as it is: the browser sets its own multipart
  // Content-Type with the boundary, which we must not overwrite.
  const isForm = typeof FormData !== "undefined" && opts.body instanceof FormData;
  if (opts.body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  if (state.imp) headers.Authorization = "Bearer " + state.imp.access;
  else if (state.access) headers.Authorization = "Bearer " + state.access;
  const body = opts.body === undefined ? undefined : isForm ? opts.body : JSON.stringify(opts.body);
  const res = await fetch(path, { method: opts.method || "GET", headers, body });
  // An expired "view as customer" token is never refreshed (there is no refresh token for it):
  // the look simply ends and the staff account comes back.
  if (res.status === 401 && state.imp) {
    exitImpersonation({ expired: true });
    throw new ApiError(401, { detail: "Phiên xem với tư cách khách đã hết hạn." });
  }
  if (res.status === 401 && !retried && (await refreshAccess())) return api(path, opts, true);
  if (res.status === 401) { logout(); throw new ApiError(401, { detail: "Phiên đăng nhập đã hết hạn." }); }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
  if (!res.ok) throw new ApiError(res.status, data);
  return data;
}
const ROLES = { viewer: 1, staff: 2, team_lead: 3, admin: 4, owner: 5 };
const can = (min, role = state.me && state.me.role) => (ROLES[role] || 0) >= (ROLES[min] || 0);
// Platform staff (people running the service), not a renting customer. Đợt A: supplier names,
// API keys and internal integrations are shown to them only — never on the customer's screens.
// While viewing as a customer ("Xem với tư cách khách") the customer's screens are shown.
const isPlatformStaff = () => !!(state.me && state.me.is_staff && !state.imp);

function logout() {
  if (state.imp) return exitImpersonation();
  // Revoke the refresh token on the server (best effort) so a copied token stops working.
  if (state.refresh) {
    fetch("/api/auth/logout/", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh: state.refresh }) }).catch(() => {});
  }
  state.access = null; state.refresh = null; state.me = null; store.set("zai.refresh", null);
  if (state.ws) { state.ws.onclose = null; state.ws.close(); state.ws = null; }
  render();
}

// --- "Xem với tư cách khách" (platform staff, read-only) -----------------------------
function closeWS() {
  if (state.ws) { state.ws.onclose = null; state.ws.close(); state.ws = null; setLive(false); }
}
// Enter: mint a short-lived read-only token for that tenant's owner and reload the whole app
// with it, so every screen shows exactly what the customer sees.
async function enterImpersonation(tenant) {
  const r = await api("/api/operator/tenants/" + tenant.id + "/impersonate/", { method: "POST" });
  state.imp = { access: r.access, tenant_name: r.tenant_name, tenant_id: r.tenant_id, username: r.username };
  closeWS();
  state.quota = null; quotaLoadedAt = 0;
  location.hash = "#/";
  try {
    await boot();
  } catch (e) {
    state.imp = null;
    throw e;
  }
  toast("Đang xem với tư cách " + r.tenant_name + " — chỉ đọc.");
}
// Leave: write the audit entry with the customer's token, then come back to the staff account.
async function exitImpersonation(opts = {}) {
  const imp = state.imp;
  state.imp = null;
  if (imp && !opts.expired) {
    fetch(IMP_EXIT_PATH, { method: "POST", keepalive: true, headers: { Authorization: "Bearer " + imp.access } }).catch(() => {});
  }
  state.access = null; state.quota = null; quotaLoadedAt = 0;
  closeWS();
  location.hash = "#/operator";
  await boot();
  toast(opts.expired
    ? "Phiên xem với tư cách khách đã hết hạn, đã quay lại tài khoản của bạn."
    : "Đã thoát chế độ xem với tư cách khách.");
}
function impBanner() {
  if (!state.imp) return null;
  const out = h("button", { class: "btn small", text: "Thoát" });
  out.addEventListener("click", () => exitImpersonation().catch((e) => toast(e.message, "error")));
  return h("div", { class: "banner warn", role: "status" },
    h("strong", { text: "Đang xem với tư cách " + state.imp.tenant_name }),
    h("span", { class: "grow small", text: "Chế độ chỉ đọc: không gửi tin, không đổi cài đặt, không xóa, không thanh toán." }),
    out);
}

// --- Real-time notifications --------------------------------------------------------
let wsRetry = 0;
async function connectWS() {
  if (!state.me || state.ws || state.imp) return;
  let ticket;
  try { ticket = await api("/api/notifications/ticket/", { method: "POST" }); } catch (e) { return scheduleWS(); }
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(proto + "//" + location.host + ticket.ws_path + "?ticket=" + encodeURIComponent(ticket.ticket));
  state.ws = ws;
  ws.onopen = () => { wsRetry = 0; setLive(true); };
  ws.onmessage = (ev) => { try { onEvent(JSON.parse(ev.data)); } catch (e) { /* ignore */ } };
  ws.onclose = () => { state.ws = null; setLive(false); scheduleWS(); };
}
function scheduleWS() {
  if (!state.me) return;
  wsRetry = Math.min(wsRetry + 1, 6);
  setTimeout(connectWS, 1000 * 2 ** wsRetry);
}
function setLive(on) {
  state.live = on;
  const dot = document.getElementById("live-dot");
  if (dot) { dot.classList.toggle("on", on); dot.title = on ? "Đang nhận thông báo trực tiếp" : "Mất kết nối thông báo, đang thử lại"; }
}
let refreshTimer = null;
function onEvent(ev) {
  const messages = {
    "message.inbound": () => "Tin mới từ " + (ev.contact_name || "khách"),
    "approval.created": () => (ev.kind === "escalation" ? "Cần người xử lý: " : ev.source === "aiva_outreach" ? "Sales AI gửi tin chăm sóc chờ duyệt: " : "Bản nháp chờ duyệt: ") + (ev.contact_name || ""),
    "owner_send.created": () => "Có nháp mới trong hộp Chờ chủ gửi",
    "ai.control": () => (ev.emergency_stop ? "AI đã dừng khẩn cấp" : "AI đã được bật lại"),
    "aiva.outbox_dead": () => (isPlatformStaff() ? "Một sự kiện gửi AIVA bị lỗi: " + ev.event : null),
    "channel.updated": () => (ev.status === "restricted" ? "Kênh " + ev.name + " bị hạn chế" : null),
    // V6.0 GĐ4: urgent alerts also pop up as a system notification (health.js).
    "alert.urgent": () => { browserNotify(ev); return "⚠ " + ev.title; },
  };
  const msg = messages[ev.type] && messages[ev.type]();
  if (msg) toast(msg, ev.type === "aiva.outbox_dead" || ev.type === "alert.urgent" || ev.status === "restricted" ? "error" : "");
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    loadStats();
    if (!current || !current.live) return;
    // Never wipe a draft being edited, nor a search box being typed into (redrawing the page
    // rebuilds the box, so the caret and the focus are lost mid-word): offer a reload instead.
    if ((state.dirty || typingInSearch()) && !current.keepsDrafts) showUpdateBar(ev); else current.live(ev);
  }, 400);
}
function showUpdateBar(ev) {
  const main = document.querySelector("main");
  if (!main || document.getElementById("update-bar")) return;
  const reload = h("button", { class: "btn small", text: "Tải lại" });
  reload.addEventListener("click", async () => {
    if (!await askConfirm("Tải lại trang? Nội dung bạn đang soạn sẽ mất.")) return;
    state.dirty = false;
    if (current && current.live) current.live(ev);
  });
  main.prepend(h("div", { id: "update-bar", class: "banner info", role: "status" },
    h("span", { class: "grow", text: "Có cập nhật mới. Nội dung bạn đang soạn vẫn được giữ nguyên." }), reload));
}
document.addEventListener("input", (e) => {
  const t = e.target;
  if (t && t.closest && t.closest("main") && t.matches("textarea, input:not([type=search]), select")) state.dirty = true;
});

// --- Shell -------------------------------------------------------------------------
// Menu by task, not by data table. `min` = lowest role that sees the item (staff get a short menu).
const NAV = [
  { href: "#/", name: "Hôm nay", icon: "home", match: /^#\/?$/ },
  { href: "#/work", name: "Việc cần làm", short: "Việc", icon: "check", badge: "work_total", match: /^#\/(work|approvals|owner-sends)/ },
  { href: "#/conversations", name: "Hội thoại", icon: "chat", match: /^#\/conversations/ },
  { href: "#/contacts", name: "Liên hệ", icon: "people", match: /^#\/(contacts|contact-groups)/ },
  { href: "#/leads", name: "Khách để lại số", icon: "phone", match: /^#\/leads/, desktop: true, min: "staff" },
  { href: "#/library", name: "Thư viện AI", icon: "image", match: /^#\/library/, desktop: true },
  { href: "#/channels", name: "Kênh Zalo", icon: "channel", match: /^#\/channels/, desktop: true, min: "admin" },
  { href: "#/groups", name: "Nhóm Zalo", icon: "groups", badge: "pending_group_drafts", match: /^#\/groups/, desktop: true, min: "team_lead" },
  { href: "#/analytics", name: "Thống kê", icon: "chart", match: /^#\/analytics/, desktop: true, min: "team_lead" },
  { href: "#/health", name: "Sức khỏe hệ thống", icon: "pulse", match: /^#\/health/, desktop: true, min: "admin" },
  { href: "#/settings", name: "Cài đặt", icon: "gear", match: /^#\/(settings|start|help|plan)/, desktop: true },
  { href: "#/operator", name: "Quản trị nền tảng", icon: "shield", match: /^#\/operator/, desktop: true, staff: true },
  { href: "#/more", name: "Thêm", icon: "more", match: /^#\/(more|leads|library|channels|groups|analytics|health|settings|start|help|plan|operator|affiliate)/, mobile: true },
];
// `staff` items (the platform operator area) are only for platform staff, never for a tenant.
const navItems = () => NAV.filter((item) => (!item.min || can(item.min)) && (!item.staff || (state.me && state.me.is_staff)));
let current = null; // { live(ev) } of the visible page

function shell(title, body) {
  loadQuota();
  const hash = location.hash || "#/";
  const nav = h("nav", { class: "nav", "aria-label": "Điều hướng chính" },
    h("div", { class: "brand desktop-only" }, h("img", { src: "/static/dashboard/icons/zalova-head-96.png", alt: "" }), h("span", { text: PRODUCT_NAME })),
    navItems().map((item) => {
      const count = item.badge && state.stats ? state.stats[item.badge] : 0;
      return h("a", {
        href: item.href,
        class: (item.match.test(hash) ? "active " : "") + (item.desktop ? "desktop-only" : item.mobile ? "mobile-only" : ""),
        "aria-current": item.match.test(hash) ? "page" : null,
      }, icon(item.icon), h("span", { class: "nav-label", "data-short": item.short || item.name, text: item.name }), count ? h("span", { class: "badge", text: count > 99 ? "99+" : count, "data-badge": item.badge }) : null);
    }));
  const top = h("header", { class: "topbar" },
    h("div", { class: "title" }, h("h1", { class: "ellipsis", text: title }), h("div", { class: "tenant ellipsis", text: (state.tenant ? state.tenant.name : "") + (state.me ? " · " + state.me.username + " (" + label("role", state.me.role) + ")" : "") })),
    h("a", { class: "btn ghost small search-btn", href: "#/search", title: "Tìm kiếm (phím /)", "aria-label": "Tìm kiếm" }, icon("search")),
    planBar(),
    h("span", { id: "live-dot", class: "live-dot" + (state.live ? " on" : ""), title: "Thông báo trực tiếp" }),
    h("button", { class: "btn ghost small" + (state.imp ? "" : " top-logout"), onclick: logout, text: state.imp ? "Thoát xem khách" : "Đăng xuất" }));
  const stop = state.stats && state.stats.emergency_stop
    ? h("div", { class: "banner danger" }, h("strong", { text: "AI đang dừng khẩn cấp." }), h("span", { class: "grow", text: "Không có tin nào được AI tự gửi." }), can("admin") ? h("button", { class: "btn small", onclick: resumeAI, text: "Bật lại AI" }) : null)
    : null;
  return h("div", { class: "shell" }, top, nav, h("main", { class: "stack" }, impBanner(), stop, body));
}

// Everything waiting for a person, shown as one number on "Việc cần làm".
function setStats(stats) {
  stats.work_total = (stats.pending_approvals || 0) + (stats.pending_owner_sends || 0) + (stats.pending_group_drafts || 0);
  state.stats = stats;
  return stats;
}
// --- Plan bar (header): current plan + the busiest quota; feature locks come from the same call.
let quotaLoadedAt = 0;
function planBar() {
  const q = state.quota;
  if (!q) return h("a", { id: "plan-bar", class: "plan-bar hidden", href: "#/plan" });
  const used = q.items.filter((i) => i.limit).sort((a, b) => (b.pct || 0) - (a.pct || 0));
  const top = used.find((i) => i.key === "channels" || i.key === "groups") || used[0];
  const level = used.some((i) => i.level === "bad") ? "bad" : used.some((i) => i.level === "warn") ? "warn" : "ok";
  const tip = "Gói " + q.tier_name + ": " + used.map((i) => i.name + " " + fmtNum(i.used) + "/" + fmtNum(i.limit) + " (" + (i.pct || 0) + "%)").join(", ") + (q.nudge ? ". " + q.nudge_text : "");
  return h("a", { id: "plan-bar", class: "plan-bar " + level, href: "#/plan", title: tip, "aria-label": tip },
    h("strong", { text: q.tier_name }),
    top ? h("span", { class: "plan-use", text: top.name + " " + fmtNum(top.used) + "/" + fmtNum(top.limit) }) : null,
    level === "ok" ? null : h("span", { class: "plan-up", text: "Nâng cấp" }));
}
// Download a file from the API. A plain <a href> cannot be used: the browser would ask for it
// without the login token and get "401" instead of the file.
async function downloadFile(path, filename) {
  const get = () => fetch(path, { headers: { Authorization: "Bearer " + (state.imp ? state.imp.access : state.access) } });
  let res = await get();
  if (res.status === 401 && !state.imp && (await refreshAccess())) res = await get();
  if (!res.ok) {
    let data = null;
    try { data = await res.json(); } catch (e) { /* not JSON */ }
    throw new ApiError(res.status, data);
  }
  const url = URL.createObjectURL(await res.blob());
  const a = h("a", { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
async function loadQuota(force) {
  if (!force && Date.now() - quotaLoadedAt < 60000) return;
  quotaLoadedAt = Date.now();
  try {
    state.quota = await api("/api/ops/quota/");
    const old = document.getElementById("plan-bar");
    if (old) old.replaceWith(planBar());
  } catch (e) { /* the bar simply stays hidden */ }
}
// A feature above the plan: { allowed, hint } (hint = "Nâng cấp gói Pro để dùng").
const featureLock = (key) => {
  const f = state.quota && state.quota.features && state.quota.features[key];
  return f && !f.allowed ? f : null;
};

async function loadStats() {
  loadQuota();
  try {
    setStats(await api("/api/dashboard/stats/"));
    for (const el of document.querySelectorAll("[data-badge]")) {
      const n = state.stats[el.dataset.badge] || 0;
      el.textContent = n > 99 ? "99+" : n;
      el.classList.toggle("hidden", !n);
    }
  } catch (e) { /* shown elsewhere */ }
}

async function emergencyStop() {
  const reason = await askText("Lý do dừng khẩn cấp (không bắt buộc):", "");
  if (reason === null) return;
  try { await api("/api/ai/emergency-stop/", { method: "POST", body: { reason } }); toast("Đã dừng AI cho toàn bộ tài khoản."); await loadStats(); route(); }
  catch (e) { toast(e.message, "error"); }
}
async function resumeAI() {
  if (!await askConfirm("Bật lại AI? Các quy tắc duyệt vẫn được áp dụng.")) return;
  try { await api("/api/ai/resume/", { method: "POST" }); toast("AI đã hoạt động lại."); await loadStats(); route(); }
  catch (e) { toast(e.message, "error"); }
}

// Redraw the visible page after an action (cards are shared by several pages).
function refreshPage() { state.dirty = false; route(); }

// --- Dialogs: replace the browser's confirm()/prompt() (unstyled, tiny on phones, and
// the text cannot be read in full). Both return a Promise.
function openDialog(build) {
  return new Promise((resolve) => {
    const dlg = h("dialog", { class: "dialog" });
    let done = false;
    const close = (value) => { if (done) return; done = true; dlg.close(); dlg.remove(); resolve(value); };
    dlg.addEventListener("cancel", (e) => { e.preventDefault(); close(null); });
    dlg.addEventListener("click", (e) => { if (e.target === dlg) close(null); }); // click on the backdrop
    const { body, focus } = build(close);
    dlg.append(body);
    document.body.append(dlg);
    dlg.showModal();
    if (focus) focus.focus();
  });
}
const dialogText = (message) => h("div", { class: "stack-tight" }, String(message).split(/\n\n+/).map((para, i) =>
  h(i === 0 ? "p" : "p", { class: i === 0 ? "dialog-title" : "muted", text: para })));
const DANGER_WORDS = /xóa|xoá|dừng|từ chối|vô hiệu|thu hồi/i;
function askConfirm(message, opts = {}) {
  const danger = opts.danger !== undefined ? opts.danger : DANGER_WORDS.test(String(message).split("\n")[0]);
  return openDialog((close) => {
    const ok = h("button", { type: "button", class: "btn " + (danger ? "danger" : "primary"), text: opts.okText || "Đồng ý" });
    const cancel = h("button", { type: "button", class: "btn ghost", text: opts.cancelText || "Hủy" });
    ok.addEventListener("click", () => close(true));
    cancel.addEventListener("click", () => close(false));
    // A dangerous action starts on "Hủy", so a stray Enter does nothing harmful.
    return { body: h("div", { class: "stack" }, dialogText(message), h("div", { class: "row dialog-actions" }, cancel, ok)), focus: danger ? cancel : ok };
  }).then((v) => v === true);
}
function askText(message, defaultValue = "", opts = {}) {
  return openDialog((close) => {
    const input = h("input", { type: "text", value: defaultValue || "", "aria-label": String(message).split("\n")[0] });
    const ok = h("button", { type: "submit", class: "btn primary", text: opts.okText || "Đồng ý" });
    const cancel = h("button", { type: "button", class: "btn ghost", text: "Hủy" });
    cancel.addEventListener("click", () => close(null));
    const form = h("form", { class: "stack" }, dialogText(message), input, h("div", { class: "row dialog-actions" }, cancel, ok));
    form.addEventListener("submit", (e) => { e.preventDefault(); close(input.value); });
    return { body: form, focus: input };
  });
}

// --- Generic pieces ----------------------------------------------------------------
const loading = () => h("div", { class: "stack" }, h("div", { class: "skeleton" }), h("div", { class: "skeleton" }));
const empty = (text) => h("div", { class: "empty card flat", text });
const errorBox = (e) => (e.status === 403 && !e.data?.code
  ? h("div", { class: "card stack", id: "no-access" }, h("strong", { text: "Trang này không dành cho vai của bạn." }),
      h("p", { class: "muted small", text: "Vai hiện tại: " + label("role", state.me && state.me.role) + ". Nếu bạn cần dùng trang này, hãy nhờ chủ tài khoản đổi vai." }),
      h("a", { class: "btn", href: "#/", text: "Về trang Hôm nay" }))
  : h("div", { class: "banner danger", text: "Không tải được dữ liệu: " + e.message }));
const chip = (text, kind, attrs) => h("span", { class: "chip " + (kind || ""), text, ...(attrs || {}) });
// Who is behind a channel: role chip ("Nick quản trị" / "Nick trợ lý (khách)") from the API's identity block.
const roleChip = (id) => (id && id.role_label ? chip(id.role_label, id.role === "assistant" ? "warn" : "info") : null);
const nickText = (id) => (id ? [id.nick_name, id.phone_masked].filter(Boolean).join(" · ") : "");
const originChip = (o) => (o === "demo" ? chip("demo", "info") : null);

async function page(title, build) {
  const holder = h("div", { class: "stack" }, loading());
  mount(shell(title, holder));
  try {
    const content = await build();
    holder.replaceChildren(content);
    restoreSearchFocus();
  } catch (e) {
    holder.replaceChildren(errorBox(e));
  }
}
function mount(node) { state.dirty = false; document.getElementById("app").replaceChildren(node); }

// "Tải thêm" button that follows the API's `next` page link and appends rows to `box`.
function moreButton(box, next, renderRow) {
  if (!next) return null;
  const btn = h("button", { class: "btn block", text: "Tải thêm" });
  let url = next;
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      const u = new URL(url, location.origin);
      const data = await api(u.pathname + u.search);
      box.append(...data.results.map(renderRow));
      url = data.next;
      if (!url) btn.remove(); else btn.disabled = false;
    } catch (e) { toast(e.message, "error"); btn.disabled = false; }
  });
  return btn;
}
// Search box + server-side results + "Tải thêm". Keeps the query across live redraws.
//
// Gõ trong ô tìm kiếm phải mượt (23/12/2026): mỗi lần gõ mà dựng lại cả danh sách là người
// dùng thấy màn hình nhấp nháy, nên ở đây (a) chỉ gọi API khi từ khóa thực sự đổi,
// (b) kết quả trùng với cái đang hiện thì giữ nguyên DOM, (c) con trỏ được đặt lại đúng chỗ
// nếu cả trang bị vẽ lại (xem `restoreSearchFocus`).
let searchFocus = null; // { key, start, end } của ô tìm kiếm người dùng đang gõ
const typingInSearch = () => {
  const el = document.activeElement;
  return !!(el && el.matches && el.matches("main input[type=search]"));
};
function restoreSearchFocus() {
  if (!searchFocus) return;
  const active = document.activeElement;
  // Người dùng đã bấm sang ô khác thì không giật con trỏ về.
  if (active && active !== document.body && active.tagName !== "HTML") return;
  const el = document.querySelector('input[type=search][data-search-key="' + CSS.escape(searchFocus.key) + '"]');
  if (!el) return;
  el.focus();
  const end = el.value.length;
  try { el.setSelectionRange(Math.min(searchFocus.start ?? end, end), Math.min(searchFocus.end ?? end, end)); } catch (e) { /* ô không hỗ trợ */ }
}
async function searchableList(o) {
  const key = o.key || o.placeholder || "search";
  const search = h("input", { type: "search", placeholder: o.placeholder, value: o.query(), "aria-label": o.placeholder, "data-search-key": key });
  const results = h("div", { class: "stack" });
  let seq = 0;
  let asked = null; // từ khóa của lần gọi API gần nhất (đặt trước khi chờ, nên gõ nhanh không gọi trùng)
  let shown = ""; // "mã các dòng đang hiện": kết quả không đổi thì không dựng lại DOM
  const remember = () => { searchFocus = { key, start: search.selectionStart, end: search.selectionEnd }; };
  for (const ev of ["focus", "input", "keyup", "click"]) search.addEventListener(ev, remember);
  search.addEventListener("blur", () => { if (searchFocus && searchFocus.key === key) searchFocus = null; });
  const load = async (force) => {
    const q = search.value.trim();
    o.setQuery(search.value);
    // Dấu cách thừa hay gõ rồi xóa về đúng từ cũ: danh sách đã đúng, không gọi lại API.
    if (!force && q === asked) return;
    asked = q;
    const mine = ++seq;
    results.setAttribute("aria-busy", "true");
    let data;
    try { data = await api(o.url(q)); } catch (e) { if (mine === seq) { results.removeAttribute("aria-busy"); results.replaceChildren(errorBox(e)); asked = null; } return; }
    if (mine !== seq) return; // a newer search already answered
    results.removeAttribute("aria-busy");
    const sig = data.results.map((r) => r.id).join(",") + "|" + (data.next || "") + "|" + q;
    if (sig === shown && results.childElementCount) return;
    shown = sig;
    const box = h("div", { class: "list" }, data.results.map(o.row));
    results.replaceChildren(data.results.length ? box : empty(o.emptyText(q)), moreButton(box, data.next, o.row) || "");
  };
  // Gọi load() không tham số: debounce chuyển tiếp cả đối tượng sự kiện, mà `load(ev)` lại
  // được hiểu là "force", nên lần gõ nào cũng gọi API dù từ khóa không đổi.
  search.addEventListener("input", debounce(() => load(), 300));
  await load(true);
  return h("div", { class: "stack" }, search, results);
}
function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

function select(name, options, value, attrs) {
  return h("select", { name, id: name, ...(attrs || {}) }, Object.entries(options).map(([v, t]) => h("option", { value: v, selected: v === value ? true : null, text: t })));
}
const field = (labelText, control) => h("div", { class: "field" }, h("label", { for: control.id || null, text: labelText }), control);
function pwField(labelText, input) {
  const toggle = h("button", { type: "button", class: "pw-toggle", "aria-label": "Hiện mật khẩu", tabindex: "-1" }, icon("eye"));
  toggle.addEventListener("click", () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    toggle.replaceChildren(icon(show ? "eyeOff" : "eye"));
    toggle.setAttribute("aria-label", show ? "Ẩn mật khẩu" : "Hiện mật khẩu");
  });
  const wrap = h("div", { class: "pw-wrap" }, input, toggle);
  return h("div", { class: "field" }, h("label", { for: input.id || null, text: labelText }), wrap);
}

// --- Pages --------------------------------------------------------------------------
