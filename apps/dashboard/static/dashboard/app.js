/* Trợ lý Zalo AI — admin UI (Phase 4). Plain JS, no build step.
 * Talks to the JWT API under /api/. All user data is inserted with textContent (no innerHTML),
 * so names and messages cannot inject markup. Real-time hints arrive over /ws/notifications/.
 */
(function () {
  "use strict";

  // --- Labels (Vietnamese UI) --------------------------------------------------------
  const L = {
    channel_type: { zalo_oa: "Zalo OA", zalo_bot: "Zalo Bot", zalo_personal: "Zalo cá nhân" },
    channel_status: { active: "Hoạt động", paused: "Tạm dừng", restricted: "Bị hạn chế", disconnected: "Chưa kết nối" },
    mode: { auto: "Tự động gửi", assist: "Soạn sẵn, chủ tự gửi" },
    reply_permission: { auto_reply: "Tự động trả lời", need_approval: "Cần duyệt", do_not_reply: "Không trả lời" },
    consent: { unknown: "Chưa rõ", granted: "Đồng ý liên hệ", withdrawn: "Đã rút đồng ý" },
    consent_source: { "": "—", zalo_inbound: "Khách chủ động nhắn", crs: "Đồng bộ từ CRS", form: "Biểu mẫu đăng ký", manual: "Nhập tay (có bằng chứng)" },
    relationship: { family: "Gia đình", friend: "Bạn bè", colleague: "Đồng nghiệp", customer: "Khách hàng", partner: "Đối tác", acquaintance: "Người quen", unknown: "Chưa rõ" },
    segment: { b2b: "B2B", b2c: "B2C", unknown: "Chưa rõ" },
    approval_status: { pending: "Chờ duyệt", approved: "Đã duyệt", rejected: "Từ chối", modified: "Duyệt có sửa", expired: "Hết hạn" },
    approval_source: { inbound_reply: "Trả lời tin đến", aiva_outreach: "Tin chăm sóc từ Sales AI" },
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
    handoff_style: { natural: "Theo Quy chế v3: mặc định tự gửi, chỉ chờ duyệt danh sách \"Hỏi chủ\"", strict: "Thận trọng: chờ duyệt mỗi khi AI thấy nên hỏi chủ (cách cũ)" },
    handoff: { asks_for_person: "Khách muốn gặp / gọi ngay", upset: "Khách bực bội", urgent: "Việc khẩn cấp", final_price: "Chốt giá / giảm giá", business_commitment: "Cam kết giao hàng / hoàn tiền / bảo hành", accept_work: "Nhận / từ chối việc", personal_data: "Thông tin cá nhân nhạy cảm", payment_or_legal: "Thanh toán / pháp lý", other: "Khác" },
    reason: (r) => {
      const map = {
        handoff_requested: "Khách muốn gặp người", low_confidence: "AI chưa chắc chắn", model_needs_human: "AI đề nghị người xử lý",
        llm_error: "Lỗi gọi AI", send_failed: "Gửi thất bại", aiva_outreach: "Sales AI đề xuất", group_default: "Theo nhóm",
        contact_default: "Theo cài đặt liên hệ", nothing_to_answer: "Không có gì để trả lời", model_refused: "AI từ chối trả lời",
      };
      if (map[r]) return map[r];
      if (r.startsWith("sensitive:") || r.startsWith("output:sensitive:")) return "Chủ đề nhạy cảm: " + r.split(":").pop();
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
    gear: "M19.4 13a7.5 7.5 0 0 0 0-2l2-1.6-2-3.4-2.4 1a7 7 0 0 0-1.7-1L15 3.5h-4L10.7 6a7 7 0 0 0-1.7 1l-2.4-1-2 3.4L4.6 11a7.5 7.5 0 0 0 0 2l-2 1.6 2 3.4 2.4-1a7 7 0 0 0 1.7 1l.3 2.5h4l.3-2.5a7 7 0 0 0 1.7-1l2.4 1 2-3.4zM12 15.5A3.5 3.5 0 1 1 15.5 12 3.5 3.5 0 0 1 12 15.5z",
  };
  const icon = (name) => s("svg", { viewBox: "0 0 24 24", "aria-hidden": "true", fill: "currentColor" }, s("path", { d: ICONS[name] }));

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
  const state = { access: null, refresh: store.get("zai.refresh"), me: null, tenant: null, stats: null, ws: null, live: false, dirty: false };

  class ApiError extends Error {
    constructor(status, data) {
      super(apiMessage(data) || "Lỗi " + status);
      this.status = status;
      this.data = data;
    }
  }
  function apiMessage(data) {
    if (!data) return "";
    if (typeof data === "string") return data;
    if (data.detail) return typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    const first = Object.entries(data)[0];
    if (!first) return "";
    const [field, value] = first;
    return field + ": " + (Array.isArray(value) ? value.join(" ") : typeof value === "object" ? JSON.stringify(value) : value);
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

  async function api(path, opts = {}, retried = false) {
    if (!state.access && state.refresh && !retried) await refreshAccess();
    const headers = { Accept: "application/json" };
    if (opts.body !== undefined) headers["Content-Type"] = "application/json";
    if (state.access) headers.Authorization = "Bearer " + state.access;
    const res = await fetch(path, { method: opts.method || "GET", headers, body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined });
    if (res.status === 401 && !retried && (await refreshAccess())) return api(path, opts, true);
    if (res.status === 401) { logout(); throw new ApiError(401, { detail: "Phiên đăng nhập đã hết hạn." }); }
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
    if (!res.ok) throw new ApiError(res.status, data);
    return data;
  }
  const ROLES = { viewer: 1, staff: 2, team_lead: 3, admin: 4, owner: 5 };
  const can = (min) => (ROLES[state.me && state.me.role] || 0) >= (ROLES[min] || 0);

  function logout() {
    // Revoke the refresh token on the server (best effort) so a copied token stops working.
    if (state.refresh) {
      fetch("/api/auth/logout/", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh: state.refresh }) }).catch(() => {});
    }
    state.access = null; state.refresh = null; state.me = null; store.set("zai.refresh", null);
    if (state.ws) { state.ws.onclose = null; state.ws.close(); state.ws = null; }
    render();
  }

  // --- Real-time notifications --------------------------------------------------------
  let wsRetry = 0;
  async function connectWS() {
    if (!state.me || state.ws) return;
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
      "aiva.outbox_dead": () => "Một sự kiện gửi AIVA bị lỗi: " + ev.event,
      "channel.updated": () => (ev.status === "restricted" ? "Kênh " + ev.name + " bị hạn chế" : null),
    };
    const msg = messages[ev.type] && messages[ev.type]();
    if (msg) toast(msg, ev.type === "aiva.outbox_dead" || ev.status === "restricted" ? "error" : "");
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(() => {
      loadStats();
      if (!current || !current.live) return;
      // Never wipe a draft being edited: offer a reload instead of redrawing the page.
      if (state.dirty) showUpdateBar(ev); else current.live(ev);
    }, 400);
  }
  function showUpdateBar(ev) {
    const main = document.querySelector("main");
    if (!main || document.getElementById("update-bar")) return;
    const reload = h("button", { class: "btn small", text: "Tải lại" });
    reload.addEventListener("click", () => {
      if (!confirm("Tải lại trang? Nội dung bạn đang soạn sẽ mất.")) return;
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
  const NAV = [
    { href: "#/", name: "Tổng quan", icon: "home", match: /^#\/?$/ },
    { href: "#/approvals", name: "Duyệt", icon: "check", badge: "pending_approvals", match: /^#\/approvals/ },
    { href: "#/conversations", name: "Hội thoại", icon: "chat", match: /^#\/conversations/ },
    { href: "#/contacts", name: "Liên hệ", icon: "people", match: /^#\/contacts/ },
    { href: "#/owner-sends", name: "Chờ chủ gửi", icon: "send", badge: "pending_owner_sends", match: /^#\/owner-sends/, desktop: true },
    { href: "#/channels", name: "Kênh Zalo", icon: "channel", match: /^#\/channels/, desktop: true },
    { href: "#/groups", name: "Nhóm Zalo", icon: "groups", badge: "pending_group_drafts", match: /^#\/groups/, desktop: true },
    { href: "#/analytics", name: "Thống kê", icon: "chart", match: /^#\/analytics/, desktop: true },
    { href: "#/settings", name: "Cài đặt", icon: "gear", match: /^#\/settings/, desktop: true },
    { href: "#/more", name: "Thêm", icon: "more", match: /^#\/(more|owner-sends|channels|groups|analytics|settings)/, mobile: true },
  ];
  let current = null; // { live(ev) } of the visible page

  function shell(title, body) {
    const hash = location.hash || "#/";
    const nav = h("nav", { class: "nav", "aria-label": "Điều hướng chính" },
      NAV.map((item) => {
        const count = item.badge && state.stats ? state.stats[item.badge] : 0;
        return h("a", {
          href: item.href,
          class: (item.match.test(hash) ? "active " : "") + (item.desktop ? "desktop-only" : item.mobile ? "mobile-only" : ""),
          "aria-current": item.match.test(hash) ? "page" : null,
        }, icon(item.icon), h("span", { text: item.name }), count ? h("span", { class: "badge", text: count > 99 ? "99+" : count, "data-badge": item.badge }) : null);
      }));
    const top = h("header", { class: "topbar" },
      h("div", { class: "title" }, h("h1", { class: "ellipsis", text: title }), h("div", { class: "tenant ellipsis", text: (state.tenant ? state.tenant.name : "") + (state.me ? " · " + state.me.username + " (" + label("role", state.me.role) + ")" : "") })),
      h("span", { id: "live-dot", class: "live-dot" + (state.live ? " on" : ""), title: "Thông báo trực tiếp" }),
      h("button", { class: "btn ghost small", onclick: logout, text: "Đăng xuất" }));
    const stop = state.stats && state.stats.emergency_stop
      ? h("div", { class: "banner danger" }, h("strong", { text: "AI đang dừng khẩn cấp." }), h("span", { class: "grow", text: "Không có tin nào được AI tự gửi." }), can("admin") ? h("button", { class: "btn small", onclick: resumeAI, text: "Bật lại AI" }) : null)
      : null;
    return h("div", { class: "shell" }, top, nav, h("main", { class: "stack" }, stop, body));
  }

  async function loadStats() {
    try {
      state.stats = await api("/api/dashboard/stats/");
      for (const el of document.querySelectorAll("[data-badge]")) {
        const n = state.stats[el.dataset.badge] || 0;
        el.textContent = n > 99 ? "99+" : n;
        el.classList.toggle("hidden", !n);
      }
    } catch (e) { /* shown elsewhere */ }
  }

  async function emergencyStop() {
    const reason = prompt("Lý do dừng khẩn cấp (không bắt buộc):", "");
    if (reason === null) return;
    try { await api("/api/ai/emergency-stop/", { method: "POST", body: { reason } }); toast("Đã dừng AI cho toàn bộ tài khoản."); await loadStats(); route(); }
    catch (e) { toast(e.message, "error"); }
  }
  async function resumeAI() {
    if (!confirm("Bật lại AI? Các quy tắc duyệt vẫn được áp dụng.")) return;
    try { await api("/api/ai/resume/", { method: "POST" }); toast("AI đã hoạt động lại."); await loadStats(); route(); }
    catch (e) { toast(e.message, "error"); }
  }

  // --- Generic pieces ----------------------------------------------------------------
  const loading = () => h("div", { class: "stack" }, h("div", { class: "skeleton" }), h("div", { class: "skeleton" }));
  const empty = (text) => h("div", { class: "empty card flat", text });
  const errorBox = (e) => h("div", { class: "banner danger", text: "Không tải được dữ liệu: " + e.message });
  const chip = (text, kind) => h("span", { class: "chip " + (kind || ""), text });
  const originChip = (o) => (o === "demo" ? chip("demo", "info") : null);

  async function page(title, build) {
    const holder = h("div", { class: "stack" }, loading());
    mount(shell(title, holder));
    try {
      const content = await build();
      holder.replaceChildren(content);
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
  async function searchableList(o) {
    const search = h("input", { type: "search", placeholder: o.placeholder, value: o.query(), "aria-label": o.placeholder });
    const results = h("div", { class: "stack" });
    let seq = 0;
    const load = async () => {
      const q = search.value.trim();
      o.setQuery(search.value);
      const mine = ++seq;
      let data;
      try { data = await api(o.url(q)); } catch (e) { if (mine === seq) results.replaceChildren(errorBox(e)); return; }
      if (mine !== seq) return; // a newer search already answered
      const box = h("div", { class: "list" }, data.results.map(o.row));
      results.replaceChildren(data.results.length ? box : empty(o.emptyText(q)), moreButton(box, data.next, o.row) || "");
    };
    search.addEventListener("input", debounce(load, 300));
    await load();
    return h("div", { class: "stack" }, search, results);
  }
  function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

  function select(name, options, value, attrs) {
    return h("select", { name, id: name, ...(attrs || {}) }, Object.entries(options).map(([v, t]) => h("option", { value: v, selected: v === value ? true : null, text: t })));
  }
  const field = (labelText, control) => h("div", { class: "field" }, h("label", { for: control.id || null, text: labelText }), control);

  // --- Pages --------------------------------------------------------------------------
  async function viewDashboard() {
    current = { live: () => viewDashboard() };
    await page("Tổng quan", async () => {
      const [stats, data, activity, onboarding] = await Promise.all([
        api("/api/dashboard/stats/"), api("/api/dashboard/analytics/?days=7"), api("/api/dashboard/activity/?limit=15"),
        api("/api/dashboard/onboarding/"),
      ]);
      state.stats = stats;
      const kpi = (value, text, href, alert) => h(href ? "a" : "div", { class: "card kpi list-item" + (alert ? " alert" : ""), href }, h("div", { class: "value", text: typeof value === "string" ? value : fmtNum(value) }), h("div", { class: "label", text }));
      const control = can("admin") && !stats.emergency_stop
        ? h("div", { class: "card row spread" }, h("div", { class: "grow" }, h("h2", { text: "Dừng khẩn cấp" }), h("p", { class: "muted small", text: "Tắt ngay mọi tin AI tự gửi trên tất cả kênh." })), h("button", { class: "btn danger", onclick: emergencyStop, text: "Dừng AI" }))
        : null;
      const restricted = stats.channels_restricted ? h("a", { class: "banner warn", href: "#/channels", text: stats.channels_restricted + " kênh đang bị hạn chế. Xem chi tiết →" }) : null;
      const onboardingLinks = { channel: "#/channels", contact: "#/contacts", conversation: "#/conversations", staff: "#/settings/staff" };
      const onboardingWidget = (!onboarding.all_done)
        ? h("div", { class: "card" },
            h("h2", { text: "🚀 Bắt đầu nhanh" }),
            h("p", { class: "muted small", text: "Hoàn thành các bước sau để sử dụng đầy đủ tính năng." }),
            h("ul", { class: "plain stack" },
              ...onboarding.steps.map(step =>
                h("li", { class: "check-item" + (step.done ? " ack" : "") },
                  h("span", { class: "chip " + (step.done ? "ok" : ""), text: step.done ? "✓" : "○" }),
                  step.done
                    ? h("span", { text: step.label })
                    : h("a", { href: onboardingLinks[step.id], text: step.label + " →" })))))
        : null;
      return h("div", { class: "stack" },
        onboardingWidget,
        restricted,
        h("div", { class: "kpis" },
          kpi(stats.pending_approvals, "Chờ duyệt", "#/approvals", stats.pending_approvals > 0),
          kpi(stats.pending_escalations, "Cần người xử lý", "#/approvals", stats.pending_escalations > 0),
          kpi(stats.messages_in_today, "Tin đến hôm nay", "#/conversations"),
          kpi(stats.ai_auto_sent_today, "AI tự trả lời hôm nay", "#/analytics"),
          kpi(stats.pending_owner_sends, "Chờ chủ gửi", "#/owner-sends", stats.pending_owner_sends > 0),
          kpi(stats.conversations_taken_over, "Đang tiếp quản", "#/conversations"),
          kpi(stats.hot_leads_open || 0, "Lead nóng đang mở", "#/analytics", (stats.hot_leads_open || 0) > 0),
          kpi(stats.conversations_assigned || 0, "Hội thoại có nhân viên", "#/conversations"),
          kpi(stats.contacts_with_consent + "/" + stats.contacts, "Liên hệ có đồng ý", "#/contacts"),
          kpi(stats.channels_active + "/" + stats.channels, "Kênh hoạt động", "#/channels")),
        control,
        h("div", { class: "grid-2" },
          h("div", { class: "card" }, h("h2", { text: "Tin nhắn 7 ngày" }), messageChart(data)),
          h("div", { class: "card" }, h("h2", { text: "Hoạt động gần đây" }), activityList(activity.results))));
    });
  }

  function messageChart(data) {
    const W = 320, H = 150, pad = 22, n = data.days.length;
    const series = [["inbound", "var(--muted)", "Tin đến"], ["ai_sent", "var(--primary)", "AI tự gửi"], ["approved_sent", "var(--ok)", "Đã duyệt gửi"]];
    const max = Math.max(1, ...series.flatMap(([k]) => data.messages[k]));
    const slot = (W - pad) / n, bw = Math.max(3, (slot - 6) / series.length);
    const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Biểu đồ tin nhắn theo ngày" });
    for (let i = 0; i <= 2; i++) {
      const y = 8 + ((H - 30) * i) / 2;
      svg.append(s("line", { x1: pad, x2: W, y1: y, y2: y, stroke: "var(--border)" }));
      svg.append(s("text", { x: 0, y: y + 3 }, String(Math.round(max * (1 - i / 2)))));
    }
    data.days.forEach((day, i) => {
      series.forEach(([key, color], j) => {
        const v = data.messages[key][i];
        const bh = ((H - 30) * v) / max;
        const rect = s("rect", { x: pad + i * slot + 3 + j * bw, y: 8 + (H - 30) - bh, width: bw - 1, height: Math.max(0, bh), fill: color, rx: 1 });
        rect.append(s("title", {}, `${day}: ${v}`));
        svg.append(rect);
      });
      svg.append(s("text", { x: pad + i * slot + slot / 2, y: H - 6, "text-anchor": "middle" }, day.slice(8, 10) + "/" + day.slice(5, 7)));
    });
    const legend = h("div", { class: "legend" }, series.map(([, color, name]) => h("span", {}, h("i", { style: null, "data-color": color }), name)));
    // CSP forbids inline styles from attributes in strict mode; set colors via JS instead.
    legend.querySelectorAll("i").forEach((el) => { el.style.background = el.dataset.color; });
    return h("div", {}, svg, legend);
  }

  function lineChart(days, series) {
    const W = 320, H = 110, pad = 28, n = days.length;
    const max = Math.max(1, ...series.flatMap((sr) => sr.values));
    const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Biểu đồ xu hướng" });
    for (let i = 0; i <= 2; i++) {
      const y = 8 + ((H - 25) * i) / 2;
      svg.append(s("line", { x1: pad, x2: W, y1: y, y2: y, stroke: "var(--border)" }));
      svg.append(s("text", { x: 0, y: y + 3 }, String(Math.round(max * (1 - i / 2)))));
    }
    const xOf = (i) => pad + (i + 0.5) * (W - pad) / n;
    const yOf = (v) => 8 + (H - 25) * (1 - v / max);
    series.forEach(({ values, color }) => {
      const pts = values.map((v, i) => `${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(" ");
      svg.append(s("polyline", { points: pts, fill: "none", "stroke-width": "2", "stroke-linejoin": "round" }));
      svg.lastElementChild.style.stroke = color;
    });
    const step = Math.max(1, Math.floor(n / 7));
    days.forEach((day, i) => {
      if (i % step === 0 || i === n - 1)
        svg.append(s("text", { x: xOf(i).toFixed(1), y: H - 6, "text-anchor": "middle" }, day.slice(8, 10) + "/" + day.slice(5, 7)));
    });
    const legend = h("div", { class: "legend" }, series.map(({ color, name }) => h("span", {}, h("i", { "data-color": color }), name)));
    legend.querySelectorAll("i").forEach((el) => { el.style.background = el.dataset.color; });
    return h("div", {}, svg, legend);
  }

  function bars(entries, labeler) {
    const max = Math.max(1, ...entries.map(([, v]) => v));
    return h("div", { class: "bars" }, entries.map(([k, v]) => {
      const fill = h("div", { class: "fill" });
      fill.style.width = (100 * v) / max + "%";
      return h("div", { class: "bar-row" }, h("span", { class: "ellipsis", text: labeler(k) }), h("div", { class: "track" }, fill), h("span", { class: "num", text: fmtNum(v) }));
    }));
  }

  function activityList(items) {
    if (!items.length) return empty("Chưa có hoạt động.");
    return h("div", { class: "list" }, items.map((it) => h("div", { class: "row small" },
      h("span", { class: "grow", text: it.label + (it.user ? " · " + it.user : "") }),
      h("span", { class: "muted", text: fmtTime(it.at) }))));
  }

  // Approvals --------------------------------------------------------------------------
  let approvalTab = "pending";
  async function viewApprovals() {
    current = { live: (ev) => { if (ev.type && ev.type.startsWith("approval")) viewApprovals(); } };
    await page("Duyệt tin", async () => {
      const qs = approvalTab === "mine" ? "status=pending&mine=1" : "status=" + approvalTab;
      const data = await api("/api/approvals/?" + qs);
      const tabs = h("div", { class: "tabs", role: "group", "aria-label": "Lọc" },
        [["pending", "Chờ duyệt"], ["mine", "Của tôi"], ["approved", "Đã duyệt"], ["rejected", "Từ chối"], ["expired", "Hết hạn"]].map(([k, t]) =>
          h("button", { class: "btn small", "aria-pressed": String(approvalTab === k), onclick: () => { approvalTab = k; viewApprovals(); }, text: t })));
      const list = data.results.length ? h("div", { class: "list" }, data.results.map(approvalCard)) : empty(approvalTab === "mine" && !(state.me && state.me.staff_ref) ? "Tài khoản của bạn chưa có mã nhân viên (staff_ref) nên chưa có mục được giao." : "Không có mục nào.");
      return h("div", { class: "stack" }, tabs, list, data.results.length ? moreButton(list, data.next, approvalCard) : null);
    });
  }

  function approvalCard(a) {
    const pending = a.status === "pending";
    const text = h("textarea", { "aria-label": "Nội dung sẽ gửi", value: a.modified_response || a.proposed_response, disabled: pending ? null : true });
    const reasons = (a.reasons || []).map((r) => chip(L.reason(r), r.includes("sensitive") ? "warn" : ""));
    const decide = async (approve, btn) => {
      btn.disabled = true;
      const edited = text.value.trim() !== (a.proposed_response || "").trim();
      const body = approve ? (edited ? { modified_response: text.value } : {}) : { reason: "" };
      try {
        await api(`/api/approvals/${a.id}/${approve ? "approve" : "reject"}/`, { method: "POST", body });
        toast(approve ? "Đã duyệt và gửi." : "Đã từ chối.");
        loadStats(); viewApprovals();
      } catch (e) { toast(e.message, "error"); btn.disabled = false; }
    };
    const approveBtn = h("button", { class: "btn primary grow", text: "Duyệt & gửi" });
    approveBtn.addEventListener("click", () => decide(true, approveBtn));
    const rejectBtn = h("button", { class: "btn", text: "Từ chối" });
    rejectBtn.addEventListener("click", () => decide(false, rejectBtn));
    return h("article", { class: "card stack" },
      h("div", { class: "row spread" },
        h("strong", { class: "grow ellipsis", text: a.contact_name || "Liên hệ #" + a.contact }),
        a.is_hot_lead ? chip("🔥 Lead nóng" + (a.hot_lead_keyword ? ": " + a.hot_lead_keyword : ""), "danger") : null,
        a.kind === "escalation" ? chip("Cần người xử lý", "danger") : chip(label("approval_source", a.source), a.source === "aiva_outreach" ? "info" : ""),
        originChip(a.data_origin)),
      a.message_text ? h("div", {}, h("h3", { text: "Khách nhắn" }), h("div", { class: "quote", text: a.message_text })) : null,
      reasons.length ? h("div", { class: "row" }, reasons) : null,
      h("div", {}, h("h3", { text: a.kind === "escalation" && !a.proposed_response ? "Câu trả lời (AI không soạn được, hãy tự viết)" : "Bản nháp" }), text),
      a.send_error ? h("div", { class: "banner danger small", text: "Lần gửi trước lỗi: " + a.send_error }) : null,
      h("div", { class: "row small muted" },
        h("span", { class: "grow", text: (a.owner_staff_ref ? "Phụ trách: " + a.owner_staff_ref + " · " : "") + "Độ tin cậy AI " + Math.round((a.ai_confidence || 0) * 100) + "%" }),
        h("span", { text: pending ? "Hết hạn " + fmtTime(a.expires_at) : label("approval_status", a.status) })),
      pending ? h("div", { class: "row" }, approveBtn, rejectBtn) : null,
      a.conversation ? h("a", { class: "small", href: "#/conversations/" + a.conversation, text: "Xem hội thoại →" }) : null);
  }

  // Conversations -----------------------------------------------------------------------
  let conversationQuery = "";
  async function viewConversations() {
    current = { live: (ev) => { if (ev.type === "message.inbound") viewConversations(); } };
    await page("Hội thoại", async () => {
      const row = (c) => h("a", { class: "card list-item row", href: "#/conversations/" + c.id },
        h("div", { class: "grow" },
          h("div", { class: "row" }, h("strong", { class: "ellipsis grow", text: c.contact_name || "#" + c.contact }), originChip(c.data_origin)),
          h("div", { class: "row small muted" },
            h("span", { class: "grow", text: "Tin cuối: " + fmtTime(c.last_message_at) }),
            c.human_takeover ? chip("Đang tiếp quản", "warn") : !c.ai_enabled ? chip("Tắt AI") : chip("AI bật", "ok"))));
      return searchableList({
        placeholder: "Tìm theo tên khách…", query: () => conversationQuery, setQuery: (q) => { conversationQuery = q; },
        url: (q) => "/api/conversations/?status=active" + (q ? "&search=" + encodeURIComponent(q) : ""),
        row, emptyText: (q) => (q ? "Không tìm thấy hội thoại." : "Chưa có hội thoại nào."),
      });
    });
  }

  async function viewConversation(id) {
    current = { live: (ev) => { if (ev.conversation_id === Number(id) || (ev.type || "").startsWith("approval")) viewConversation(id); } };
    await page("Hội thoại", async () => {
      const [conv, msgs] = await Promise.all([api(`/api/conversations/${id}/`), api(`/api/conversations/${id}/messages/?latest=1&page_size=100`)]);
      const contact = await api(`/api/contacts/${conv.contact}/`);
      const list = h("div", { class: "messages" }, msgs.results.map((m) => h("div", { class: "bubble " + (m.direction === "inbound" ? "in" : "out") },
        m.content,
        h("div", { class: "meta", text: fmtTime(m.created_at) + (m.direction === "outbound" ? (m.is_ai_generated ? (m.was_approved ? " · AI, đã duyệt" : " · AI tự gửi") : " · Nhân viên") : "") }))));
      const act = async (path, body, msg) => {
        try { await api(`/api/conversations/${id}/${path}`, { method: path ? "POST" : "PATCH", body }); toast(msg); viewConversation(id); }
        catch (e) { toast(e.message, "error"); }
      };
      const controls = can("admin") ? h("div", { class: "row" },
        conv.human_takeover
          ? h("button", { class: "btn", onclick: () => act("release/", undefined, "Đã trả hội thoại cho AI."), text: "Trả cho AI" })
          : h("button", { class: "btn", onclick: () => act("takeover/", {}, "Bạn đang tiếp quản; AI im lặng."), text: "Tiếp quản" }),
        h("button", { class: "btn ghost", onclick: () => act("", { ai_enabled: !conv.ai_enabled }, conv.ai_enabled ? "Đã tắt AI cho hội thoại này." : "Đã bật AI cho hội thoại này."), text: conv.ai_enabled ? "Tắt AI hội thoại này" : "Bật AI hội thoại này" })) : null;
      const box = h("textarea", { "aria-label": "Soạn tin trả lời", placeholder: "Nhập tin trả lời…" });
      const send = h("button", { class: "btn primary", text: "Gửi" });
      send.addEventListener("click", async () => {
        if (!box.value.trim()) return;
        send.disabled = true;
        try {
          const res = await api(`/api/conversations/${id}/reply/`, { method: "POST", body: { text: box.value } });
          toast(res && res.detail ? res.detail : "Đã gửi.");
          viewConversation(id);
        } catch (e) { toast(e.message, "error"); send.disabled = false; }
      });
      return h("div", { class: "stack" },
        h("div", { class: "card stack" },
          h("div", { class: "row spread" }, h("a", { href: "#/contacts/" + contact.id, class: "grow" }, h("strong", { text: contact.display_name })), conv.is_hot_lead ? chip("🔥 Lead nóng", "danger") : null, originChip(conv.data_origin)),
          h("div", { class: "row" }, chip(label("relationship", contact.relationship_type)), chip(label("reply_permission", contact.reply_permission)), chip(label("consent", contact.consent_status), contact.has_consent ? "ok" : "")),
          conv.assigned_to ? h("div", { class: "row small muted" }, h("span", { text: "Phụ trách: " }), h("strong", { text: conv.assigned_to_name || conv.assigned_to })) : null,
          conv.human_takeover ? h("div", { class: "banner warn small", text: "Đang có người tiếp quản" + (conv.takeover_until ? " đến " + fmtTime(conv.takeover_until) : "") + ". AI không trả lời." }) : null,
          controls),
        msgs.results.length ? list : empty("Chưa có tin nhắn."),
        can("admin") ? h("div", { class: "composer row" }, h("div", { class: "grow" }, box), send) : null);
    });
  }

  // Owner sends -----------------------------------------------------------------------
  async function viewOwnerSends() {
    current = { live: (ev) => { if ((ev.type || "").startsWith("owner_send")) viewOwnerSends(); } };
    await page("Chờ chủ gửi", async () => {
      const data = await api("/api/owner-sends/?status=pending");
      const intro = h("p", { class: "muted small", text: "Kênh ở chế độ “Soạn sẵn, chủ tự gửi”: sao chép bản nháp, gửi trong Zalo của bạn rồi bấm “Đã gửi”." });
      if (!data.results.length) return h("div", { class: "stack" }, intro, empty("Không có nháp nào chờ gửi."));
      return h("div", { class: "stack" }, intro, h("div", { class: "list" }, data.results.map((p) => {
        const act = async (path, msg) => { try { await api(`/api/owner-sends/${p.id}/${path}/`, { method: "POST" }); toast(msg); loadStats(); viewOwnerSends(); } catch (e) { toast(e.message, "error"); } };
        return h("article", { class: "card stack" },
          h("div", { class: "quote", text: p.draft_text }),
          h("div", { class: "row small muted" }, h("span", { class: "grow", text: fmtTime(p.created_at) }), originChip(p.data_origin)),
          h("div", { class: "row" },
            h("button", { class: "btn", onclick: async () => { try { await navigator.clipboard.writeText(p.draft_text); toast("Đã sao chép."); } catch (e) { toast("Không sao chép được, hãy chọn và sao chép tay.", "error"); } }, text: "Sao chép" }),
            can("admin") ? h("button", { class: "btn primary grow", onclick: () => act("mark-sent", "Đã đánh dấu đã gửi."), text: "Đã gửi" }) : null,
            can("admin") ? h("button", { class: "btn ghost", onclick: () => act("dismiss", "Đã bỏ qua."), text: "Bỏ qua" }) : null),
          h("a", { class: "small", href: "#/conversations/" + p.conversation, text: "Xem hội thoại →" }));
      })));
    });
  }

  // Contacts -------------------------------------------------------------------------
  let contactQuery = "";
  async function viewContacts() {
    current = null;
    await page("Liên hệ", async () => {
      const row = (c) => h("a", { class: "card list-item", href: "#/contacts/" + c.id },
        h("div", { class: "row" }, h("strong", { class: "grow ellipsis", text: c.display_name }), originChip(c.data_origin)),
        h("div", { class: "row small" }, chip(label("relationship", c.relationship_type)), chip(label("reply_permission", c.reply_permission)), chip(label("consent", c.consent_status), c.has_consent ? "ok" : c.consent_status === "withdrawn" ? "danger" : "")));
      return searchableList({
        placeholder: "Tìm theo tên, mã Zalo, mã CRS…", query: () => contactQuery, setQuery: (q) => { contactQuery = q; },
        url: (q) => "/api/contacts/" + (q ? "?search=" + encodeURIComponent(q) : ""),
        row, emptyText: (q) => (q ? "Không tìm thấy liên hệ." : "Chưa có liên hệ."),
      });
    });
  }

  async function viewContact(id) {
    current = null;
    await page("Liên hệ", async () => {
      const [c, memory] = await Promise.all([api(`/api/contacts/${id}/`), api(`/api/contacts/${id}/memory/`)]);
      const name = h("input", { id: "display_name", value: c.display_name });
      const rel = select("relationship_type", L.relationship, c.relationship_type);
      const perm = select("reply_permission", L.reply_permission, c.reply_permission);
      const notes = h("textarea", { id: "relationship_notes", value: c.relationship_notes || "" });
      const consent = select("consent_status", L.consent, c.consent_status);
      const source = select("consent_source", L.consent_source, c.consent_source || "");
      const save = h("button", { class: "btn primary block", text: "Lưu thay đổi" });
      save.addEventListener("click", async () => {
        save.disabled = true;
        const body = { display_name: name.value, relationship_type: rel.value, reply_permission: perm.value, relationship_notes: notes.value };
        if (consent.value !== c.consent_status || source.value !== (c.consent_source || "")) { body.consent_status = consent.value; body.consent_source = source.value; }
        try { await api(`/api/contacts/${id}/`, { method: "PATCH", body }); toast("Đã lưu."); viewContact(id); }
        catch (e) { toast(e.message, "error"); save.disabled = false; }
      });
      const readOnly = !can("admin");
      if (readOnly) [name, rel, perm, notes, consent, source].forEach((el) => { el.disabled = true; });
      return h("div", { class: "stack" },
        h("div", { class: "card stack" },
          h("div", { class: "row" }, h("h2", { class: "grow", text: c.display_name }), originChip(c.data_origin)),
          h("dl", { class: "kv" },
            h("dt", { text: "Phân khúc" }), h("dd", { text: label("segment", c.segment) }),
            h("dt", { text: "Mã khách CRS" }), h("dd", { text: c.crs_customer_id || "—" }),
            h("dt", { text: "NV phụ trách" }), h("dd", { text: c.owner_staff_ref || "—" }),
            h("dt", { text: "Đồng ý lúc" }), h("dd", { text: fmtTime(c.consent_at) + (c.consent_source ? " (" + label("consent_source", c.consent_source) + ")" : "") }),
            h("dt", { text: "Đã nhắn trước" }), h("dd", { text: c.has_messaged_first ? "Có" : "Chưa" }))),
        h("div", { class: "card" },
          field("Tên hiển thị", name), field("Quan hệ", rel), field("Quyền trả lời", perm), field("Ghi chú quan hệ", notes),
          h("h3", { class: "field", text: "Đồng ý liên hệ (consent)" }),
          h("p", { class: "muted small", text: "Chỉ đánh dấu “Đồng ý” khi có bằng chứng; luôn ghi nguồn. CRS là nguồn chính, thay đổi ở đây được báo sang CRS khi bật tích hợp." }),
          field("Trạng thái", consent), field("Nguồn", source),
          readOnly ? h("p", { class: "muted small", text: "Bạn chỉ có quyền xem." }) : h("div", { class: "field" }, save)),
        h("div", { class: "card" }, h("h2", { text: "AI ghi nhớ về liên hệ này" }),
          memory.results.length ? h("div", { class: "list" }, memory.results.map((m) => h("div", { class: "row small" }, h("span", { class: "grow", text: m.content }), chip("mức " + m.importance)))) : empty("Chưa có ghi nhớ.")));
    });
  }

  // Channels --------------------------------------------------------------------------
  async function viewChannels() {
    current = { live: (ev) => { if (ev.type === "channel.updated") viewChannels(); } };
    // Back from the Zalo OA consent page: the server redirects to #/channels?status=...&message=...
    const back = new URLSearchParams((location.hash.split("?")[1]) || "");
    if (back.get("message")) {
      toast(back.get("message"), back.get("status") === "success" ? "" : "error");
      history.replaceState(null, "", "#/channels");
    }
    await page("Kênh Zalo", async () => {
      const data = await api("/api/channels/");
      const addBtn = can("owner") ? h("a", { class: "btn primary block", href: "#/channels/connect", text: "+ Kết nối kênh Zalo" }) : null;
      if (!data.results.length) {
        return h("div", { class: "stack" },
          empty(can("owner") ? "Chưa có kênh nào. Bấm nút bên dưới để kết nối số Zalo, Zalo OA hoặc Zalo Bot của bạn." : "Chưa có kênh nào. Chủ tài khoản cần kết nối kênh Zalo."),
          addBtn);
      }
      return h("div", { class: "stack" }, addBtn, h("div", { class: "list" }, data.results.map((ch) => {
        const statusKind = { active: "ok", restricted: "danger", paused: "warn" }[ch.status] || "";
        const toggleMode = async () => {
          const mode = ch.mode === "auto" ? "assist" : "auto";
          try { await api(`/api/channels/${ch.id}/`, { method: "PATCH", body: { mode } }); toast("Đã đổi chế độ."); viewChannels(); }
          catch (e) { toast(e.message, "error"); }
        };
        const personal = ch.channel_type === "zalo_personal";
        const stopped = ch.status === "restricted" || ch.status === "paused";
        // The stored Zalo session no longer works: "resume" cannot help, only a new QR login.
        const sessionExpired = personal && ch.status === "restricted" && /session_expired/.test(ch.last_error || "");
        // Personal channel stopped by itself (restriction sign) or by the emergency stop: only
        // the owner may run it again, after checking the Zalo account on the phone.
        const resumePersonal = async () => {
          const reviewed = ch.status === "restricted";
          const question = reviewed
            ? "Kênh đã tự dừng vì có dấu hiệu bị hạn chế (" + (ch.last_error || "") + ").\n\nAnh/chị đã mở Zalo trên điện thoại và thấy tài khoản vẫn bình thường (không bị khóa, không có cảnh báo)? Bấm OK để chạy lại kênh."
            : "Chạy lại kênh này?";
          if (!confirm(question)) return;
          try {
            await api(`/api/personal-channels/${ch.id}/resume/`, { method: "POST", body: { restriction_reviewed: reviewed } });
            toast("Đã chạy lại kênh. Hệ thống sẽ nối lại phiên Zalo trong ít giây.");
            viewChannels();
          } catch (e) { toast(e.message, "error"); }
        };
        // Owner only. The server stops the Zalo session first, then archives the channel:
        // it no longer counts toward the plan, history (conversations, contacts) is kept.
        const removeChannel = async () => {
          const neverConnected = ch.status === "disconnected" && !ch.connected_at;
          const msg = `Xóa kênh “${ch.name}”?\n\n` +
            (neverConnected ? "" : "Phiên Zalo của kênh sẽ bị dừng ngay, AI không nhận/gửi tin trên kênh này nữa.\n") +
            "Kênh không còn tính vào giới hạn gói. Hội thoại và liên hệ cũ vẫn được lưu.";
          if (!confirm(msg)) return;
          if (!neverConnected) {
            const typed = prompt(`Để chắc chắn, gõ lại đúng tên kênh: ${ch.name}`, "");
            if (typed === null) return;
            if (typed.trim() !== ch.name.trim()) { toast("Tên kênh không khớp, chưa xóa.", "error"); return; }
          }
          try { await api(`/api/channels/${ch.id}/`, { method: "DELETE" }); toast("Đã xóa kênh."); viewChannels(); }
          catch (e) { toast(e.message, "error"); }
        };
        const stopPersonal = async () => {
          const reason = prompt("Lý do dừng khẩn cấp kênh này (có thể để trống):", "");
          if (reason === null) return;
          try { await api(`/api/personal-channels/${ch.id}/emergency-stop/`, { method: "POST", body: { reason } }); toast("Đã dừng kênh."); viewChannels(); }
          catch (e) { toast(e.message, "error"); }
        };
        return h("article", { class: "card stack" },
          h("div", { class: "row" }, h("strong", { class: "grow ellipsis", text: ch.name }), chip(label("channel_type", ch.channel_type), "info"), originChip(ch.data_origin)),
          h("div", { class: "row small" }, chip(label("channel_status", ch.status), statusKind), chip(label("mode", ch.mode)), ch.channel_type === "zalo_personal" ? chip(ch.risk_acknowledged ? "Đã xác nhận rủi ro" : "Chưa xác nhận rủi ro", ch.risk_acknowledged ? "" : "warn") : null),
          ch.last_error ? h("div", { class: "banner danger small", text: sessionExpired ? "Phiên đăng nhập Zalo đã hết hạn (Zalo đã đăng xuất, thường do số này mở Zalo Web/PC ở nơi khác). AI không nhận được tin nhắn cho tới khi chủ tài khoản bấm “Quét lại mã QR”." : ch.last_error }) : null,
          h("div", { class: "row small muted" }, h("span", { text: "Kết nối: " + fmtTime(ch.connected_at) })),
          h("div", { class: "row small" }, h("span", { class: "muted", text: "AI trên kênh này: " }), h("span", { text: label("channel_speak_as", (ch.config || {}).speak_as || "") + ((ch.config || {}).assistant_name ? " · " + ch.config.assistant_name : "") })),
          can("admin") ? personaEditor(ch) : null,
          can("admin") ? h("div", { class: "row" },
            h("button", { class: "btn small", onclick: toggleMode, text: ch.mode === "auto" ? "Chuyển sang: chủ tự gửi" : "Chuyển sang: tự động gửi" }),
            personal && stopped && can("owner") && !sessionExpired ? h("button", { class: "btn small primary", onclick: resumePersonal, text: "Chạy lại kênh" }) : null,
            personal && stopped && can("owner") ? h("a", { class: "btn small" + (sessionExpired ? " primary" : ""), href: `#/channels/${ch.id}/connect`, text: "Quét lại mã QR" }) : null,
            personal && ch.status === "active" ? h("button", { class: "btn small danger", onclick: stopPersonal, text: "Dừng khẩn cấp kênh" }) : null,
            ch.status === "disconnected" && can("owner") ? h("a", { class: "btn small primary", href: `#/channels/${ch.id}/connect`, text: "Kết nối" }) : null,
            can("owner") ? h("button", { class: "btn small ghost danger-text", onclick: removeChannel, text: "Xóa kênh" }) : null) : null);
      })));
    });
  }

  // Per-channel AI role: the owner's own account answers as the owner, a second account
  // added to consult customers introduces itself by name ("Tôi là AI - Trợ lý Thầy Sơn").
  function personaEditor(ch) {
    const cfg = ch.config || {};
    const role = h("select", {}, Object.entries(L.channel_speak_as).map(([v, t]) => h("option", { value: v, selected: v === (cfg.speak_as || "") ? true : null, text: t })));
    const name = h("input", { value: cfg.assistant_name || "", maxlength: 100, placeholder: "Ví dụ: AI - Trợ lý Thầy Sơn" });
    const save = async () => {
      try {
        await api(`/api/channels/${ch.id}/persona/`, { method: "PATCH", body: { speak_as: role.value, assistant_name: name.value.trim() } });
        toast("Đã lưu vai trò AI cho kênh này.");
        viewChannels();
      } catch (e) { toast(e.message, "error"); }
    };
    return h("details", { class: "small" }, h("summary", { text: "Đổi vai trò AI trên kênh này" }),
      h("div", { class: "stack" },
        h("div", { class: "field" }, h("label", { text: "AI trả lời với vai trò" }), role),
        h("div", { class: "field" }, h("label", { text: "Tên trợ lý trên kênh này (để trống = theo cài đặt chung)" }), name),
        h("p", { class: "muted small", text: "Trợ lý tư vấn khách: lần đầu xưng \"Tôi\", gọi \"Anh/Chị\" và tự giới thiệu bằng tên trợ lý; sau đó xưng Em/Anh/Cháu/Tôi theo ngữ cảnh và tên lưu trong danh bạ." }),
        h("button", { class: "btn small primary", onclick: save, text: "Lưu" })));
  }

  // Nhóm Zalo (Trợ lý nhóm học viên): bật/tắt nhóm, duyệt/gửi tin trả lời trong nhóm.
  // Every reply card names its target group first (the owner manages many groups and must
  // never guess where a message is going), and handled replies stay visible in their own
  // tabs with when/who/how they were sent.
  let groupQuery = "";
  let groupDraftTab = "pending";
  let groupDraftGroup = ""; // "" = mọi nhóm, otherwise the group id as a string
  const GROUP_DRAFT_TABS = [["pending", "Chờ duyệt"], ["sent", "Đã gửi"], ["rejected", "Từ chối"], ["expired", "Hết hạn"]];
  const groupLabel = (g) => g.name || "Nhóm " + g.zalo_group_id;
  // 0 = không giới hạn (mặc định).
  const limitText = (g) =>
    g.max_replies_per_hour || g.max_replies_per_day
      ? `tối đa ${g.max_replies_per_hour || "∞"} lần/giờ và ${g.max_replies_per_day || "∞"} lần/ngày`
      : "không giới hạn số lần trả lời";

  async function viewGroups() {
    current = { live: (ev) => { if (ev.type === "group.updated" || ev.type === "group_draft.created" || ev.type === "group_draft.updated") viewGroups(); } };
    await page("Nhóm Zalo", async () => {
      const groupParam = groupDraftGroup ? "group=" + encodeURIComponent(groupDraftGroup) : "";
      const [counts, drafts, groupsPage] = await Promise.all([
        api("/api/group-drafts/counts/" + (groupParam ? "?" + groupParam : "")),
        api("/api/group-drafts/?status=" + groupDraftTab + (groupParam ? "&" + groupParam : "")),
        api("/api/groups/?page_size=200"),
      ]);
      const allGroups = groupsPage.results;
      const byId = Object.fromEntries(allGroups.map((g) => [String(g.id), g]));
      if (groupDraftGroup && !byId[groupDraftGroup]) groupDraftGroup = ""; // group gone / other tenant
      return h("div", { class: "stack" }, groupOverview(allGroups), groupDraftSection(counts, drafts, allGroups, byId), await groupListSection());
    });
  }

  // One-line health summary so the owner sees at a glance what is running and what waits.
  function groupOverview(groups) {
    const active = groups.filter((g) => g.status === "active");
    const auto = active.filter((g) => g.auto_send);
    const pending = groups.reduce((n, g) => n + (g.pending_drafts || 0), 0);
    const heldInAuto = auto.filter((g) => g.pending_drafts).length;
    return h("div", { class: "group-summary" },
      summaryTile(active.length, "nhóm đang chạy"),
      summaryTile(auto.length, "nhóm tự động gửi"),
      summaryTile(pending, "tin chờ duyệt", pending > 0),
      heldInAuto ? h("div", { class: "banner warn small group-summary-wide", text: `${heldInAuto} nhóm đang bật Tự động gửi nhưng vẫn có tin bị giữ lại chờ duyệt. Xem lý do trên từng tin bên dưới.` }) : null);
  }
  const summaryTile = (n, text, alert) => h("div", { class: "card kpi" + (alert ? " alert" : "") }, h("div", { class: "value", text: fmtNum(n) }), h("div", { class: "label", text }));

  function groupDraftSection(counts, drafts, groups, byId) {
    const tabs = h("div", { class: "tabs", role: "group", "aria-label": "Lọc theo trạng thái" },
      GROUP_DRAFT_TABS.filter(([k]) => k !== "expired" || counts.expired || groupDraftTab === "expired").map(([k, t]) =>
        h("button", { class: "btn small", "aria-pressed": String(groupDraftTab === k), onclick: () => { groupDraftTab = k; viewGroups(); }, text: `${t} (${fmtNum(counts[k] || 0)})` })));
    const groupSelect = h("select", { "aria-label": "Lọc theo nhóm", class: "group-filter" },
      h("option", { value: "", text: "Tất cả nhóm" }),
      groups.map((g) => h("option", { value: String(g.id), selected: String(g.id) === groupDraftGroup ? true : null, text: groupLabel(g) + (g.pending_drafts ? ` (${g.pending_drafts} chờ)` : "") })));
    groupSelect.addEventListener("change", () => { groupDraftGroup = groupSelect.value; viewGroups(); });
    const filtered = groupDraftGroup && byId[groupDraftGroup];
    const emptyText = {
      pending: filtered ? `Nhóm “${groupLabel(filtered)}” không có tin nào chờ duyệt.` : "Không có tin nào chờ duyệt. Khi thành viên @ trợ lý hoặc trả lời tin của trợ lý, bản nháp sẽ hiện ở đây (nhóm bật Tự động gửi thì tin được gửi luôn và nằm ở tab Đã gửi).",
      sent: "Chưa có tin nào được gửi" + (filtered ? " vào nhóm này." : "."),
      rejected: "Chưa có tin nào bị từ chối.",
      expired: "Không có tin nào hết hạn.",
    }[groupDraftTab];
    const list = drafts.results.length ? h("div", { class: "list" }, drafts.results.map(groupDraftCard)) : empty(emptyText);
    return h("section", { class: "stack", id: "group-drafts" },
      h("h2", { text: "Tin trả lời trong nhóm" }),
      h("div", { class: "row group-filters" }, h("div", { class: "grow" }, tabs), groupSelect),
      filtered ? h("div", { class: "row small" }, chip("Đang xem nhóm: " + groupLabel(filtered), "info"),
        h("button", { class: "btn small ghost", onclick: () => { groupDraftGroup = ""; viewGroups(); }, text: "Bỏ lọc" })) : null,
      list,
      drafts.results.length ? moreButton(list, drafts.next, groupDraftCard) : null);
  }

  async function groupListSection() {
    const syncBtn = can("admin") ? h("button", { class: "btn small", onclick: syncGroups, text: "Đồng bộ nhóm" }) : null;
    const groupList = await searchableList({
      placeholder: "Tìm nhóm theo tên…", query: () => groupQuery, setQuery: (q) => { groupQuery = q; },
      url: (q) => "/api/groups/" + (q ? "?search=" + encodeURIComponent(q) : ""),
      row: groupCard, emptyText: (q) => (q ? "Không tìm thấy nhóm nào." : "Chưa có nhóm nào. Thêm trợ lý vào nhóm Zalo (tài khoản phụ), rồi bấm \"Đồng bộ nhóm\" để lấy danh sách, hoặc chờ có tin nhắn mới."),
    });
    return h("section", { class: "stack" },
      h("div", { class: "row" }, h("h2", { class: "grow", text: "Danh sách nhóm" }), syncBtn),
      groupList);
  }

  // Jump to the reply list, filtered to one group.
  function showGroupDrafts(g, tab) {
    groupDraftGroup = String(g.id);
    if (tab) groupDraftTab = tab;
    viewGroups().then(() => { const el = document.getElementById("group-drafts"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); });
  }

  async function syncGroups(ev) {
    const btn = ev && ev.currentTarget;
    if (btn) { btn.disabled = true; btn.textContent = "Đang đồng bộ…"; }
    try {
      const groups = await api("/api/groups/sync/", { method: "POST" });
      toast(`Đã đồng bộ, tìm thấy ${groups.length} nhóm.`);
      viewGroups();
    } catch (e) {
      toast(e.message, "error");
      if (btn) { btn.disabled = false; btn.textContent = "Đồng bộ nhóm"; }
    }
  }

  // What the assistant does in this group right now, in plain words.
  function groupModeText(g) {
    if (g.status === "removed") return "Trợ lý đã bị mời ra khỏi nhóm này, không đọc và không gửi gì.";
    if (g.status === "paused") return "Đang tạm dừng: trợ lý không đọc và không trả lời nhóm này.";
    if (g.status !== "active") return "Chưa bật: trợ lý không đọc tin của nhóm này.";
    return g.auto_send
      ? "Tự động gửi: khi được @ hoặc trích dẫn, trợ lý trả lời ngay, không chờ duyệt."
      : "Chờ duyệt: trợ lý soạn bản nháp, anh bấm Gửi thì tin mới vào nhóm.";
  }

  function groupCard(g) {
    const statusKind = { active: "ok", paused: "warn", removed: "danger", off: "" }[g.status] || "";
    const busy = (btn, on, text) => { btn.disabled = on; if (text) btn.textContent = text; };
    const toggle = async (ev) => {
      const btn = ev.currentTarget;
      const turningOn = g.status !== "active";
      if (turningOn && !confirm(`Bật trợ lý cho nhóm “${groupLabel(g)}”?\n\nTrợ lý sẽ đọc tin trong nhóm và soạn trả lời khi được nhắc tên hoặc khi có người trả lời tin của trợ lý, ${limitText(g)}.`)) return;
      if (!turningOn && !confirm(`Tạm dừng nhóm “${groupLabel(g)}”?\n\nTrợ lý ngừng đọc và trả lời nhóm này. Tự động gửi cũng sẽ tắt, khi bật lại cần bật lại tự động gửi.`)) return;
      busy(btn, true, turningOn ? "Đang bật…" : "Đang dừng…");
      try {
        await api(`/api/groups/${g.id}/${turningOn ? "enable" : "disable"}/`, { method: "POST" });
        toast(turningOn ? `Đã bật trợ lý cho nhóm “${groupLabel(g)}”.` : `Đã tạm dừng nhóm “${groupLabel(g)}”.`);
        viewGroups();
      } catch (e) { toast(e.message, "error"); busy(btn, false, turningOn ? "Bật trợ lý" : "Tạm dừng"); }
    };
    const toggleAutoSend = async (ev) => {
      const btn = ev.currentTarget;
      if (!g.auto_send && !confirm(`Bật tự động gửi cho nhóm “${groupLabel(g)}”?\n\nTrợ lý sẽ gửi thẳng câu trả lời vào nhóm ngay, KHÔNG chờ anh duyệt từng tin, ${limitText(g)}. Tin nào không gửi được sẽ nằm lại ở “Chờ duyệt” kèm lý do.`)) return;
      busy(btn, true, "Đang lưu…");
      try {
        await api(`/api/groups/${g.id}/auto-send/`, { method: "POST" });
        toast(g.auto_send ? `Đã tắt tự động gửi cho nhóm “${groupLabel(g)}”.` : `Đã bật tự động gửi cho nhóm “${groupLabel(g)}”.`);
        viewGroups();
      } catch (e) { toast(e.message, "error"); busy(btn, false, g.auto_send ? "Tắt tự động gửi" : "Bật tự động gửi"); }
    };
    const pendingBtn = g.pending_drafts
      ? h("button", { class: "btn small pending-pill", onclick: () => showGroupDrafts(g, "pending"), text: `${g.pending_drafts} tin chờ duyệt →`, "aria-label": `Xem ${g.pending_drafts} tin chờ duyệt của nhóm ${groupLabel(g)}` })
      : null;
    return h("article", { class: "card stack" },
      h("div", { class: "row" },
        h("strong", { class: "grow ellipsis", text: groupLabel(g), title: groupLabel(g) }),
        chip(label("group_status", g.status), statusKind),
        g.status === "active" ? chip(g.auto_send ? "Tự động gửi" : "Chờ duyệt từng tin", g.auto_send ? "ok" : "") : null,
        originChip(g.data_origin)),
      h("div", { class: "small", text: groupModeText(g) }),
      h("div", { class: "row small muted" },
        h("span", { text: `${fmtNum(g.member_count)} thành viên` }),
        h("span", { text: `· ${limitText(g)}` }),
        h("span", { text: "· Lần gửi gần nhất: " + (g.last_sent_at ? fmtTime(g.last_sent_at) : "chưa có") })),
      g.status === "removed" ? h("div", { class: "banner warn small", text: "Trợ lý đã bị mời ra khỏi nhóm này." }) : null,
      h("div", { class: "row" },
        pendingBtn,
        h("button", { class: "btn small ghost", onclick: () => showGroupDrafts(g, g.pending_drafts ? "pending" : "sent"), text: "Xem tin của nhóm" }),
        g.status !== "removed" && can("owner") ? h("button", { class: "btn small" + (g.status === "active" ? " ghost danger-text" : " primary"), onclick: toggle, text: g.status === "active" ? "Tạm dừng" : "Bật trợ lý" }) : null,
        g.status === "active" && can("owner") ? h("button", { class: "btn small ghost", onclick: toggleAutoSend, text: g.auto_send ? "Tắt tự động gửi" : "Bật tự động gửi" }) : null));
  }

  // Why a pending reply did not go out on its own, in words the owner can act on.
  function groupDraftHoldNote(d) {
    if (d.status !== "pending") return null;
    if (d.group_status !== "active") {
      return h("div", { class: "banner warn small", text: `Nhóm đang ${label("group_status", d.group_status).toLowerCase()}, chưa gửi được. Bật lại nhóm trong “Danh sách nhóm” để gửi.` });
    }
    if (d.group_auto_send) {
      return h("div", { class: "banner warn small" },
        h("strong", { text: "Nhóm bật Tự động gửi nhưng tin này bị giữ lại." }),
        h("span", { text: d.hold_reason ? "Lý do: " + d.hold_reason : "Lý do: chưa ghi nhận (thường là hết hạn mức trả lời của nhóm hoặc mất kết nối Zalo lúc gửi)." }),
        h("span", { text: "Kiểm tra nội dung rồi bấm Gửi để gửi tay." }));
    }
    return d.hold_reason ? h("div", { class: "banner warn small", text: "Lần gửi trước lỗi: " + d.hold_reason }) : null;
  }

  function groupDraftCard(d) {
    const pending = d.status === "pending";
    const statusKind = { pending: "warn", sent: "ok", rejected: "danger", expired: "" }[d.status] || "";
    const asker = d.trigger_from_name || "Thành viên";
    const errorSlot = h("div", { role: "alert" });
    const head = h("div", { class: "row" },
      h("span", { class: "group-target grow" },
        h("span", { class: "muted small", text: "Nhóm" }),
        h("strong", { class: "ellipsis", text: d.group_name, title: d.group_name })),
      chip(label("draft_status", d.status), statusKind));
    const original = h("div", { class: "stack-tight" },
      h("div", { class: "row small muted" }, h("span", { class: "grow", text: `${asker} hỏi` }), h("span", { text: fmtTime(d.trigger_at || d.created_at) })),
      h("div", { class: "quote", text: d.trigger_text || "(không có nội dung chữ)" }));
    if (!pending) {
      const who = d.status === "sent"
        ? (d.sent_by === "auto" ? "Tự động gửi" : "Gửi bởi " + (d.handled_by_name || "người duyệt"))
        : d.status === "rejected" ? "Từ chối bởi " + (d.handled_by_name || "người duyệt") : "Không được xử lý kịp";
      return h("article", { class: "card stack" + (d.status === "sent" ? "" : " muted-card") },
        head, original,
        h("div", { class: "stack-tight" },
          h("div", { class: "small muted", text: d.status === "sent" ? "Trợ lý đã trả lời" : "Bản nháp (không gửi)" }),
          h("div", { class: "quote reply", text: d.draft_text })),
        h("div", { class: "row small muted" },
          h("span", { class: "grow", text: who }),
          h("span", { text: fmtTime(d.handled_at) })));
    }
    const text = h("textarea", { rows: "3", "aria-label": `Câu trả lời gửi vào nhóm ${d.group_name}` });
    text.value = d.draft_text;
    const sendBtn = h("button", { class: "btn primary grow", text: "Gửi vào nhóm" });
    const rejectBtn = h("button", { class: "btn ghost danger-text", text: "Từ chối" });
    const setBusy = (on, which) => {
      sendBtn.disabled = on; rejectBtn.disabled = on; text.disabled = on;
      sendBtn.textContent = on && which === "send" ? "Đang gửi…" : "Gửi vào nhóm";
      rejectBtn.textContent = on && which === "reject" ? "Đang từ chối…" : "Từ chối";
    };
    const fail = (e) => {
      errorSlot.replaceChildren(h("div", { class: "banner danger small", text: "Chưa gửi được: " + e.message }));
      toast(e.message, "error");
      setBusy(false);
    };
    const done = (msg) => { state.dirty = false; toast(msg); loadStats(); viewGroups(); };
    sendBtn.addEventListener("click", async () => {
      const body = text.value.trim();
      if (!body) { errorSlot.replaceChildren(h("div", { class: "banner danger small", text: "Câu trả lời đang trống." })); text.focus(); return; }
      errorSlot.replaceChildren();
      setBusy(true, "send");
      try {
        await api(`/api/group-drafts/${d.id}/send/`, { method: "POST", body: { text: body } });
        done(`Đã gửi vào nhóm “${d.group_name}”.`);
      } catch (e) { fail(e); }
    });
    rejectBtn.addEventListener("click", async () => {
      if (!confirm(`Từ chối, không gửi câu trả lời này vào nhóm “${d.group_name}”?`)) return;
      setBusy(true, "reject");
      try {
        await api(`/api/group-drafts/${d.id}/reject/`, { method: "POST" });
        done("Đã từ chối, tin không được gửi.");
      } catch (e) { fail(e); }
    });
    return h("article", { class: "card stack" + (d.group_auto_send ? " held-card" : "") },
      head,
      groupDraftHoldNote(d),
      original,
      field(d.mention_name ? `Trả lời (sẽ nhắc @${d.mention_name})` : "Trả lời", text),
      errorSlot,
      h("div", { class: "row" }, sendBtn, rejectBtn));
  }

  // Connect a Zalo channel (owner): pick the type, then QR (personal), OA consent or Bot token.
  const CONNECT_TYPES = [
    ["zalo_personal", "Zalo cá nhân", "Dùng số Zalo của bạn. Đăng nhập bằng cách quét mã QR trên điện thoại, không cần nhập số điện thoại hay mật khẩu."],
    ["zalo_oa", "Zalo OA", "Trang Zalo Official Account của doanh nghiệp. Đăng nhập Zalo bằng tài khoản quản trị OA để cấp quyền."],
    ["zalo_bot", "Zalo Bot", "Bot tạo trên Zalo Bot Platform. Dán mã token của bot."],
  ];
  let loginPoll = null;
  function stopLoginPoll() { if (loginPoll) { clearTimeout(loginPoll); loginPoll = null; } }

  async function viewChannelConnect(id) {
    current = null;
    stopLoginPoll();
    if (!can("owner")) {
      await page("Kết nối kênh Zalo", async () => empty("Chỉ Chủ tài khoản mới kết nối được kênh Zalo."));
      return;
    }
    const backLink = h("a", { class: "btn small ghost", href: "#/channels", text: "← Danh sách kênh" });
    if (!id) {
      await page("Kết nối kênh Zalo", async () => {
        let chosen = "zalo_personal";
        const name = h("input", { id: "ch_name", maxlength: "255", placeholder: "VD: Zalo bán hàng Công ty ABC" });
        const options = CONNECT_TYPES.map(([value, title, desc]) => {
          const radio = h("input", { type: "radio", name: "ch_type", value, checked: value === chosen ? true : null });
          radio.addEventListener("change", () => { chosen = value; });
          return h("label", { class: "card flat check choice" }, radio, h("span", { class: "grow" }, h("strong", { text: title }), h("span", { class: "muted small choice-desc", text: desc })));
        });
        const btn = h("button", { class: "btn primary block", text: "Tiếp tục" });
        btn.addEventListener("click", async () => {
          const label_ = CONNECT_TYPES.find((t) => t[0] === chosen)[1];
          btn.disabled = true;
          try {
            const ch = await api("/api/channels/", { method: "POST", body: { channel_type: chosen, name: name.value.trim() || label_, mode: "assist" } });
            location.hash = `#/channels/${ch.id}/connect`;
          } catch (e) { toast(e.message, "error"); btn.disabled = false; }
        });
        return h("div", { class: "stack" }, backLink,
          h("div", { class: "card stack" }, h("h2", { text: "1. Chọn loại kênh" }), ...options),
          h("div", { class: "card stack" }, h("h2", { text: "2. Đặt tên kênh" }), field("Tên kênh (để phân biệt khi có nhiều kênh)", name), btn));
      });
      return;
    }
    await page("Kết nối kênh Zalo", async () => {
      const ch = await api(`/api/channels/${id}/`);
      const head = h("div", { class: "card" }, h("div", { class: "row" }, h("strong", { class: "grow ellipsis", text: ch.name }), chip(label("channel_type", ch.channel_type), "info"), chip(label("channel_status", ch.status))));
      let body;
      if (ch.channel_type === "zalo_personal") body = await connectPersonal(ch);
      else if (ch.channel_type === "zalo_oa") body = connectOA(ch);
      else body = connectBot(ch);
      return h("div", { class: "stack" }, backLink, head, body);
    });
  }

  async function connectPersonal(ch) {
    if (!ch.risk_acknowledged) {
      const stmt = await api(`/api/channels/${ch.id}/risk-statement/`);
      const fullName = h("input", { id: "risk_name", maxlength: "255", placeholder: "Họ và tên chủ tài khoản Zalo" });
      const agree = h("input", { type: "checkbox", id: "risk_agree" });
      const btn = h("button", { class: "btn primary block", text: "Ký xác nhận" });
      btn.addEventListener("click", async () => {
        if (!agree.checked || !fullName.value.trim()) { toast("Hãy đánh dấu đồng ý và nhập họ tên.", "error"); return; }
        btn.disabled = true;
        try {
          await api(`/api/channels/${ch.id}/acknowledge-risk/`, { method: "POST", body: { full_name: fullName.value.trim(), statement_version: stmt.statement_version, accepted: true } });
          toast("Đã ghi nhận xác nhận rủi ro.");
          viewChannelConnect(String(ch.id));
        } catch (e) { toast(e.message, "error"); btn.disabled = false; }
      });
      return h("div", { class: "card stack" },
        h("h2", { text: "Bước 1: Xác nhận rủi ro" }),
        h("p", { class: "muted small", text: "Zalo cá nhân không có API chính thức. Hãy đọc kỹ và ký xác nhận trước khi đăng nhập." }),
        h("div", { class: "banner warn small prewrap", text: stmt.statement_text }),
        h("label", { class: "check", for: "risk_agree" }, agree, h("span", { text: "Tôi là chủ tài khoản Zalo này, đã đọc và đồng ý với nội dung trên." })),
        field("Họ và tên (ký xác nhận)", fullName), btn);
    }
    const box = h("div", { class: "stack" });
    const startBtn = h("button", { class: "btn primary block", text: ch.status === "active" ? "Đăng nhập lại bằng mã QR" : "Tạo mã QR để đăng nhập" });
    const startLogin = async () => {
      stopLoginPoll();
      startBtn.disabled = true;
      try {
        const qr = await api(`/api/personal-channels/${ch.id}/login/start/`, { method: "POST" });
        const status = h("p", { class: "small", text: "Đang chờ quét mã…" });
        box.replaceChildren(
          h("img", { src: qr.qr_image, alt: "Mã QR đăng nhập Zalo", class: "qr-image", width: "240", height: "240" }),
          h("ol", { class: "small" },
            h("li", { text: "Mở ứng dụng Zalo trên điện thoại của chủ tài khoản." }),
            h("li", { text: "Bấm biểu tượng quét mã QR (góc trên bên phải) và quét mã này." }),
            h("li", { text: "Bấm Đăng nhập trên điện thoại để xác nhận." })),
          h("p", { class: "muted small", text: "Mã hết hạn lúc " + fmtTime(qr.expires_at) + "." }),
          status);
        const hash = location.hash;
        const poll = async () => {
          if (location.hash !== hash) return stopLoginPoll();
          try {
            const r = await api(`/api/personal-channels/${ch.id}/login/status/`, { method: "POST", body: { login_id: qr.login_id } });
            if (r.state === "confirmed") {
              toast("Đã kết nối Zalo: " + (r.display_name || r.account_id || ""));
              location.hash = "#/channels";
              return;
            }
            if (r.state === "expired" || r.state === "failed") {
              status.textContent = r.state === "expired" ? "Mã QR đã hết hạn. Bấm tạo mã mới." : "Đăng nhập không thành công. Bấm tạo mã mới.";
              startBtn.disabled = false;
              return;
            }
            if (r.state === "scanned") status.textContent = "Đã quét. Hãy bấm Đăng nhập trên điện thoại…";
          } catch (e) { status.textContent = e.message; startBtn.disabled = false; return; }
          loginPoll = setTimeout(poll, 3000);
        };
        loginPoll = setTimeout(poll, 3000);
        startBtn.disabled = false;
      } catch (e) { toast(e.message, "error"); startBtn.disabled = false; }
    };
    startBtn.addEventListener("click", startLogin);
    return h("div", { class: "card stack" },
      h("h2", { text: "Bước 2: Quét mã QR bằng Zalo trên điện thoại" }),
      h("p", { class: "muted small", text: "Không cần nhập số điện thoại hay mật khẩu. Hệ thống nhận ra số Zalo của bạn sau khi quét. Mỗi số Zalo chỉ gắn được với một kênh đang chạy: nếu số này đang chạy ở kênh khác, hãy xóa hoặc đăng xuất kênh đó trước (quét ở đây sẽ làm Zalo ngắt phiên của kênh kia)." }),
      startBtn, box);
  }

  function connectOA(ch) {
    const btn = h("button", { class: "btn primary block", text: ch.status === "active" ? "Kết nối lại Zalo OA" : "Đăng nhập Zalo để cấp quyền OA" });
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        const r = await api(`/api/channels/${ch.id}/oauth/start/`, { method: "POST" });
        location.href = r.authorize_url;
      } catch (e) { toast(e.message, "error"); btn.disabled = false; }
    });
    return h("div", { class: "card stack" },
      h("h2", { text: "Cấp quyền cho Zalo OA" }),
      h("ol", { class: "small" },
        h("li", { text: "Bấm nút bên dưới, trang Zalo sẽ mở ra." }),
        h("li", { text: "Đăng nhập bằng tài khoản Zalo đang quản trị OA, chọn đúng OA và bấm Cho phép." }),
        h("li", { text: "Zalo đưa bạn quay lại đây và kênh chuyển sang Hoạt động." })),
      btn);
  }

  function connectBot(ch) {
    const token = h("input", { id: "bot_token", type: "password", autocomplete: "off", placeholder: "Dán token của bot" });
    const delivery = select("bot_delivery", { webhook: "Webhook (khuyên dùng khi có tên miền)", polling: "Hỏi định kỳ (máy không có tên miền công khai)" }, "webhook");
    const btn = h("button", { class: "btn primary block", text: "Kết nối Bot" });
    btn.addEventListener("click", async () => {
      if (!token.value.trim()) { toast("Hãy dán token của bot.", "error"); return; }
      btn.disabled = true;
      try {
        await api(`/api/channels/${ch.id}/bot/connect/`, { method: "POST", body: { bot_token: token.value.trim(), delivery: delivery.value } });
        toast("Đã kết nối Zalo Bot.");
        location.hash = "#/channels";
      } catch (e) { toast(e.message, "error"); btn.disabled = false; }
    });
    return h("div", { class: "card stack" },
      h("h2", { text: "Nhập token Zalo Bot" }),
      h("p", { class: "muted small", text: "Lấy token trong Zalo Bot Platform (bot.zapps.me) ở phần quản lý bot. Token được mã hóa khi lưu." }),
      field("Token", token), field("Cách nhận tin", delivery), btn);
  }

  // Analytics -------------------------------------------------------------------------
  let analyticsDays = 7;
  async function viewAnalytics() {
    current = null;
    await page("Thống kê", async () => {
      const data = await api("/api/dashboard/analytics/?days=" + analyticsDays);
      const tabs = h("div", { class: "tabs" }, [7, 30, 90].map((d) => h("button", { class: "btn small", "aria-pressed": String(analyticsDays === d), onclick: () => { analyticsDays = d; viewAnalytics(); }, text: d + " ngày" })));
      const sum = (arr) => arr.reduce((a, b) => a + b, 0);
      const totalIn = sum(data.messages.inbound), aiSent = sum(data.messages.ai_sent), approvedSent = sum(data.messages.approved_sent);
      const outcomes = Object.entries(data.ai_outcomes).filter(([, v]) => v > 0);
      const approvals = Object.entries(data.approvals).filter(([, v]) => v > 0);
      const hotTotal = data.hot_leads_total || 0;
      const convCreated = (data.conversations || {}).created || [];
      const hotLeadsSeries = (data.hot_leads || {}).hot_leads || [];
      const exportBtn = h("a", { class: "btn small ghost", href: "/api/dashboard/analytics/export/?days=" + analyticsDays, download: "analytics.csv", text: "⬇ Xuất CSV" });
      const staffRows = (data.staff_stats || []).length
        ? h("table", { class: "data-table" },
            h("thead", {}, h("tr", {}, h("th", { text: "Nhân viên" }), h("th", { text: "Phụ trách" }), h("th", { text: "Đang xử lý" }), h("th", { text: "Đã lưu trữ" }), h("th", { text: "Lead nóng" }))),
            h("tbody", {}, ...(data.staff_stats || []).map((r) => h("tr", {},
              h("td", { text: r.username }), h("td", { text: fmtNum(r.total) }),
              h("td", { text: fmtNum(r.active) }), h("td", { text: fmtNum(r.archived) }), h("td", { text: fmtNum(r.hot) })))))
        : empty("Chưa có phân công.");
      const channelRows = (data.channel_stats || []).length
        ? h("table", { class: "data-table" },
            h("thead", {}, h("tr", {}, h("th", { text: "Kênh" }), h("th", { text: "Tin nhắn" }), h("th", { text: "Đến" }), h("th", { text: "AI gửi" }))),
            h("tbody", {}, ...(data.channel_stats || []).map((r) => h("tr", {},
              h("td", {}, h("span", { text: r.channel_name || "—" }), h("span", { class: "muted small", text: " (" + (r.channel_type || "") + ")" })),
              h("td", { text: fmtNum(r.messages) }), h("td", { text: fmtNum(r.inbound) }), h("td", { text: fmtNum(r.ai_sent) })))))
        : empty("Chưa có dữ liệu kênh.");
      return h("div", { class: "stack" }, h("div", { class: "row spread" }, tabs, exportBtn),
        h("div", { class: "kpis" },
          h("div", { class: "card kpi" }, h("div", { class: "value", text: fmtNum(totalIn) }), h("div", { class: "label", text: "Tin đến" })),
          h("div", { class: "card kpi" }, h("div", { class: "value", text: fmtNum(aiSent) }), h("div", { class: "label", text: "AI tự gửi" })),
          h("div", { class: "card kpi" }, h("div", { class: "value", text: fmtNum(approvedSent) }), h("div", { class: "label", text: "Gửi sau khi duyệt" })),
          h("div", { class: "card kpi" + (hotTotal > 0 ? " alert" : "") }, h("div", { class: "value", text: fmtNum(hotTotal) }), h("div", { class: "label", text: "Lead nóng" })),
          h("div", { class: "card kpi" }, h("div", { class: "value", text: data.approval_median_minutes === null ? "—" : data.approval_median_minutes + "′" }), h("div", { class: "label", text: "Thời gian duyệt (trung vị)" }))),
        h("div", { class: "grid-2" },
          h("div", { class: "card" }, h("h2", { text: "Tin nhắn theo ngày" }), messageChart(data)),
          h("div", { class: "card" }, h("h2", { text: "Xu hướng hội thoại & lead nóng" }),
            lineChart(data.days, [
              { name: "Hội thoại mới", color: "var(--primary)", values: convCreated },
              { name: "Lead nóng", color: "var(--alert, #e55)", values: hotLeadsSeries },
            ]))),
        h("div", { class: "grid-2" },
          h("div", { class: "card" }, h("h2", { text: "AI đã xử lý thế nào" }), outcomes.length ? bars(outcomes, (k) => label("outcome", k)) : empty("Chưa có dữ liệu."),
            h("p", { class: "muted small", text: "Độ tin cậy trung bình: " + (data.ai_avg_confidence === null ? "—" : Math.round(data.ai_avg_confidence * 100) + "%") })),
          h("div", { class: "card" }, h("h2", { text: "Hàng đợi duyệt" }), approvals.length ? bars(approvals, (k) => label("approval_status", k)) : empty("Chưa có dữ liệu."))),
        h("div", { class: "card" }, h("div", { class: "row spread" }, h("h2", { text: "Hiệu suất nhân viên" })), staffRows),
        h("div", { class: "card" }, h("h2", { text: "Chi tiết theo kênh" }), channelRows),
        h("div", { class: "grid-2" },
          h("div", { class: "card" }, h("h2", { text: "Theo loại kênh" }), Object.keys(data.messages_by_channel_type).length ? bars(Object.entries(data.messages_by_channel_type), (k) => label("channel_type", k)) : empty("Chưa có dữ liệu.")),
          h("div", { class: "card" }, h("h2", { text: "Sử dụng Claude API" }), h("dl", { class: "kv" },
            h("dt", { text: "Số lần gọi" }), h("dd", { text: fmtNum(data.llm.calls) }),
            h("dt", { text: "Token vào" }), h("dd", { text: fmtNum(data.llm.input) }),
            h("dt", { text: "Token ra" }), h("dd", { text: fmtNum(data.llm.output) }),
            h("dt", { text: "Token đọc từ cache" }), h("dd", { text: fmtNum(data.llm.cache_read) })))));
    });
  }

  // More (mobile) --------------------------------------------------------------------
  function viewMore() {
    current = null;
    const items = [["#/owner-sends", "Chờ chủ gửi", "pending_owner_sends"], ["#/channels", "Kênh Zalo"], ["#/groups", "Nhóm Zalo", "pending_group_drafts"], ["#/analytics", "Thống kê"], ["#/settings", "Cài đặt"]];
    mount(shell("Thêm", h("div", { class: "list" }, items.map(([href, t, badge]) => h("a", { class: "card list-item row", href },
      h("span", { class: "grow", text: t }), badge && state.stats && state.stats[badge] ? h("span", { class: "badge", text: state.stats[badge] }) : null, h("span", { class: "muted", text: "›" }))))));
  }

  // Settings --------------------------------------------------------------------------
  function viewSettings() {
    current = null;
    const items = [
      ["#/settings/ai", "Trợ lý AI", "Hồ sơ chủ tài khoản, phong cách giao tiếp, công khai là trợ lý"],
      ["#/settings/rules", "Quy tắc trả lời", "Khi nào AI tự trả lời, khi nào cần duyệt"],
      ["#/settings/aiva", "Tích hợp AIVA", "Chế độ, hàng đợi sự kiện, nhật ký trao đổi"],
      ["#/settings/account", "Tài khoản & người dùng", "Thông tin tenant, người dùng và vai trò"],
      can("owner") ? ["#/settings/kpi", "KPI và hiệu quả", "Đo hiệu quả trợ lý AI theo tuần (mặc định tắt)"] : null,
      can("admin") ? ["#/settings/staff", "Nhân viên", "Mời nhân viên, phân quyền, kênh phụ trách"] : null,
      can("admin") ? ["#/settings/audit", "Nhật ký hệ thống", "Lịch sử thao tác của tất cả người dùng"] : null,
      (state.me && state.me.is_staff) ? ["#/operator", "Operator Console", "Quản lý tất cả tenants (staff only)"] : null,
    ].filter(Boolean);
    mount(shell("Cài đặt", h("div", { class: "list" }, items.map(([href, t, d]) => h("a", { class: "card list-item", href }, h("strong", { text: t }), h("div", { class: "muted small", text: d }))))));
  }

  const lines = (v) => (Array.isArray(v) ? v.join("\n") : "");
  const TONE_GROUPS = ["family", "friend", "colleague", "customer", "partner", "acquaintance", "unknown"];
  const TONE_HINT = { family: "Ví dụ: ấm áp, gọi con là con, hay dặn dò", friend: "Ví dụ: thoải mái, hay đùa, xưng mình/cậu", colleague: "Ví dụ: ngắn gọn, đi thẳng việc", customer: "Ví dụ: lịch sự, xưng anh/em, tư vấn tận tình", partner: "Ví dụ: chuyên nghiệp, rõ ràng", acquaintance: "Ví dụ: thân thiện, lịch sự", unknown: "Ví dụ: lịch sự, hỏi xem cần giúp gì" };
  const toList = (v) => v.split("\n").map((x) => x.trim()).filter(Boolean);

  async function viewSettingsAI() {
    current = null;
    await page("Trợ lý AI", async () => {
      const [profile, style, control] = await Promise.all([api("/api/ai/profile/"), api("/api/ai/style/"), api("/api/ai/control/")]);
      const ro = !can("admin");
      const f = {
        owner_name: h("input", { id: "owner_name", value: profile.owner_name || "", placeholder: "Ví dụ: Sơn" }),
        owner_gender: select("owner_gender", L.owner_gender, profile.owner_gender || ""),
        occupation: h("input", { id: "occupation", value: profile.occupation || "" }),
        expertise: h("textarea", { id: "expertise", value: lines(profile.expertise_areas) }),
        education: h("input", { id: "education", value: profile.education || "", placeholder: "Ví dụ: Thạc sĩ Quản trị kinh doanh" }),
        traits: h("textarea", { id: "personality_traits", value: lines(profile.personality_traits), placeholder: "Vui vẻ\nThẳng thắn\nQuan tâm gia đình" }),
        values: h("textarea", { id: "values_and_beliefs", value: profile.values_and_beliefs || "", placeholder: "Ví dụ: Giữ chữ tín, khách hàng là người nhà" }),
        knowledge: h("textarea", { id: "custom_knowledge", value: profile.custom_knowledge || "", placeholder: "Dịch vụ, khung giá, câu hỏi khách hay hỏi, địa chỉ văn phòng, lịch làm việc..." }),
        knowledge_url: h("input", { id: "knowledge_url", type: "url", value: profile.knowledge_url || "", placeholder: "Ví dụ: https://aitangtoc.com" }),
        avoid: h("textarea", { id: "topics_to_avoid", value: lines(profile.topics_to_avoid) }),
        formality: h("input", { id: "formality", type: "number", min: "1", max: "10", value: style.formality_level }),
        emoji: select("emoji_usage", L.emoji, style.emoji_usage),
        greeting: h("input", { id: "greeting", value: style.typical_greeting || "" }),
        farewell: h("input", { id: "farewell", value: style.typical_farewell || "" }),
        samples: h("textarea", { id: "samples", value: lines(style.sample_messages) }),
        phrases: h("textarea", { id: "language_patterns", value: lines((style.language_patterns || {}).phrases), placeholder: "nhé\nok em\ncảm ơn em nhiều" }),
        tone: Object.fromEntries(TONE_GROUPS.map((k) => [k, h("input", { id: "tone_" + k, value: (style.tone_by_relationship || {})[k] || "", placeholder: TONE_HINT[k] })])),
        disclose: h("input", { type: "checkbox", id: "disclose", checked: control.disclose_ai_when_asked ? true : null }),
        handoff: select("handoff_style", L.handoff_style, control.handoff_style || "natural"),
        speak_as: select("speak_as", L.speak_as, control.speak_as || "owner"),
        assistant_name: h("input", { id: "assistant_name", value: control.assistant_name || "", placeholder: "Ví dụ: Trợ lý AI của Cô Ưng Quyên" }),
      };
      if (ro) [...Object.values(f), ...Object.values(f.tone)].forEach((el) => { el.disabled = true; });
      const save = h("button", { class: "btn primary block", text: "Lưu" });
      save.addEventListener("click", async () => {
        save.disabled = true;
        try {
          await api("/api/ai/profile/", { method: "PATCH", body: { owner_name: f.owner_name.value.trim(), owner_gender: f.owner_gender.value, occupation: f.occupation.value, expertise_areas: toList(f.expertise.value), education: f.education.value.trim(), personality_traits: toList(f.traits.value), values_and_beliefs: f.values.value.trim(), custom_knowledge: f.knowledge.value, knowledge_url: f.knowledge_url.value.trim(), topics_to_avoid: toList(f.avoid.value) } });
          const tone = Object.fromEntries(Object.entries(f.tone).map(([k, el]) => [k, el.value.trim()]).filter(([, v]) => v));
          const patterns = { ...(style.language_patterns || {}), phrases: toList(f.phrases.value) };
          await api("/api/ai/style/", { method: "PATCH", body: { formality_level: Number(f.formality.value), emoji_usage: f.emoji.value, typical_greeting: f.greeting.value, typical_farewell: f.farewell.value, sample_messages: toList(f.samples.value), language_patterns: patterns, tone_by_relationship: tone } });
          await api("/api/ai/control/", { method: "PATCH", body: { disclose_ai_when_asked: f.disclose.checked, handoff_style: f.handoff.value, speak_as: f.speak_as.value, assistant_name: f.assistant_name.value.trim() } });
          toast("Đã lưu cài đặt AI.");
        } catch (e) { toast(e.message, "error"); }
        save.disabled = false;
      });
      return h("div", { class: "stack" },
        h("div", { class: "banner info" }, "Bộ não Zalo AI (cách trả lời tự nhiên như người thật, xưng hô, an toàn, khi nào chờ bạn duyệt) đã áp dụng sẵn cho mọi tài khoản. Phần dưới đây chỉ để AI hiểu thêm về bạn: bạn là ai, làm nghề gì, nói chuyện thế nào. Không cần dán lại quy tắc của bộ não."),
        h("div", { class: "card" }, h("h2", { text: "Hồ sơ chủ tài khoản" }),
          field("Tên của bạn (AI dùng khi nhắc tới bạn với người nhắn)", f.owner_name),
          field("Giới tính (để AI xưng bố/mẹ, anh/chị cho đúng)", f.owner_gender),
          field("Nghề nghiệp / vai trò", f.occupation), field("Lĩnh vực chuyên môn (mỗi dòng một mục)", f.expertise),
          field("Học vấn", f.education), field("Tính cách (mỗi dòng một nét)", f.traits), field("Quan điểm, giá trị sống", f.values),
          field("Kiến thức riêng AI cần biết (dịch vụ, khung giá, câu hỏi thường gặp...)", f.knowledge),
          field("Trang web của bạn (AI tự đọc mỗi tuần để trả lời về tổ chức của bạn trước khi tìm trên mạng)", f.knowledge_url),
          h("p", { class: "muted", text: profile.knowledge_site_error ? "Chưa đọc được trang: " + profile.knowledge_site_error : (profile.knowledge_site_fetched_at ? "AI đã đọc trang lúc " + new Date(profile.knowledge_site_fetched_at).toLocaleString("vi-VN") + " (" + (profile.knowledge_site_text || "").length + " ký tự)." : (profile.knowledge_url ? "AI sẽ đọc trang trong ít phút sau khi lưu." : "")) }),
          field("Chủ đề tránh nói (mỗi dòng một mục)", f.avoid)),
        h("div", { class: "card" }, h("h2", { text: "Phong cách giao tiếp" }),
          field("Mức trang trọng (1–10)", f.formality), field("Dùng emoji", f.emoji), field("Câu chào quen dùng", f.greeting),
          field("Câu kết quen dùng", f.farewell), field("Từ ngữ, cách nói hay dùng (mỗi dòng một mục)", f.phrases),
          field("Tin mẫu của bạn (mỗi dòng một tin)", f.samples)),
        h("div", { class: "card" }, h("h2", { text: "Giọng điệu với từng nhóm người" }),
          h("p", { class: "muted small", text: "Để trống nếu muốn AI tự nhận ra. AI dùng dòng đúng với mối quan hệ của người đang nhắn (sửa ở trang Liên hệ)." }),
          ...TONE_GROUPS.map((k) => field(L.relationship[k], f.tone[k]))),
        h("div", { class: "card stack" }, field("AI trả lời với vai trò", f.speak_as),
          field("Tên trợ lý (khi trả lời với vai trò trợ lý)", f.assistant_name),
          field("Khi nào AI chuyển cho bạn duyệt", f.handoff),
          h("label", { class: "check", for: "disclose" }, f.disclose, "Khi khách hỏi thật lòng, trợ lý nói mình là trợ lý AI của bạn")),
        ro ? h("p", { class: "muted small", text: "Bạn chỉ có quyền xem." }) : save);
    });
  }

  async function viewSettingsRules() {
    current = null;
    await page("Quy tắc trả lời", async () => {
      const [rules, groups] = await Promise.all([api("/api/permissions/rules/"), api("/api/contact-groups/")]);
      const groupName = Object.fromEntries(groups.results.map((g) => [g.id, g.name]));
      const list = rules.results.length ? h("div", { class: "list" }, rules.results.map((r) => h("article", { class: "card stack" },
        h("div", { class: "row" }, h("strong", { class: "grow", text: r.name }), chip("ưu tiên " + r.priority), r.is_active ? chip("Đang bật", "ok") : chip("Tắt")),
        h("div", { class: "row small" }, chip(label("rule_action", r.action), r.action === "auto_reply" ? "info" : "warn"),
          r.contact_group ? chip("Nhóm: " + (groupName[r.contact_group] || r.contact_group)) : null,
          r.time_range_start ? chip(r.time_range_start.slice(0, 5) + "–" + r.time_range_end.slice(0, 5)) : null,
          (r.keyword_triggers || []).length ? chip("Từ khóa: " + r.keyword_triggers.join(", ")) : null),
        can("admin") ? h("div", { class: "row" },
          h("button", { class: "btn small", onclick: async () => { try { await api(`/api/permissions/rules/${r.id}/`, { method: "PATCH", body: { is_active: !r.is_active } }); viewSettingsRules(); } catch (e) { toast(e.message, "error"); } }, text: r.is_active ? "Tắt" : "Bật" }),
          h("button", { class: "btn small ghost", onclick: async () => { if (!confirm("Xóa quy tắc “" + r.name + "”?")) return; try { await api(`/api/permissions/rules/${r.id}/`, { method: "DELETE" }); viewSettingsRules(); } catch (e) { toast(e.message, "error"); } }, text: "Xóa" })) : null))) : empty("Chưa có quy tắc.");
      let form = null;
      if (can("admin")) {
        const name = h("input", { id: "rule_name", placeholder: "Ví dụ: Khách hàng hỏi giá cần duyệt" });
        const action = select("rule_action", L.rule_action, "need_approval");
        const group = select("rule_group", { "": "— Mọi liên hệ —", ...groupName }, "");
        const keywords = h("input", { id: "rule_keywords", placeholder: "giá, báo giá, hợp đồng" });
        const priority = h("input", { id: "rule_priority", type: "number", value: "10" });
        const add = h("button", { class: "btn primary block", text: "Thêm quy tắc" });
        add.addEventListener("click", async () => {
          if (!name.value.trim()) return toast("Cần đặt tên quy tắc.", "error");
          try {
            await api("/api/permissions/rules/", { method: "POST", body: { name: name.value, action: action.value, contact_group: group.value ? Number(group.value) : null, keyword_triggers: keywords.value.split(",").map((x) => x.trim()).filter(Boolean), priority: Number(priority.value) || 0 } });
            toast("Đã thêm quy tắc."); viewSettingsRules();
          } catch (e) { toast(e.message, "error"); }
        });
        form = h("div", { class: "card" }, h("h2", { text: "Thêm quy tắc" }), field("Tên", name), field("Hành động", action), field("Áp dụng cho nhóm", group), field("Từ khóa kích hoạt (phân cách bằng dấu phẩy)", keywords), field("Độ ưu tiên (cao hơn xét trước)", priority), h("div", { class: "field" }, add));
      }
      return h("div", { class: "stack" },
        h("p", { class: "muted small", text: "Hỏi về giá, hợp đồng, tiền luôn cần người duyệt; khách đòi gặp người luôn được chuyển cho người, bất kể quy tắc." }),
        list, form);
    });
  }

  // Phase 6: real-data (live) enrollment of this tenant — review, owner acknowledgement, stop.
  function liveCard(lv) {
    const en = lv.enrollment;
    const stText = { acknowledged: "Chủ tài khoản đã xác nhận — chờ vận hành kích hoạt", active: "Đang trao đổi dữ liệu thật", paused: "Tạm dừng", revoked: "Đã thu hồi xác nhận" };
    const liveAction = async (op, body) => { try { await api(`/api/integrations/aiva/live/${op}/`, { method: "POST", body }); toast("Đã cập nhật."); viewSettingsAIVA(); } catch (e) { toast(e.message, "error"); } };
    const levelChip = { ok: ["Đạt", "ok"], warn: ["Chú ý", "warn"], fail: ["Chưa đạt", "danger"] };
    const checks = lv.review.checks.map((c) => h("li", { class: "check-item" }, chip(levelChip[c.level][0], levelChip[c.level][1]), h("span", { class: "small", text: c.message + (c.count != null ? ` (${c.count})` : "") })));
    const parts = [h("h2", { text: "Kết nối dữ liệu thật (live)" }),
      h("div", { class: "banner " + (lv.live_exchange ? "danger" : "info") }, lv.live_exchange ? "Đang trao đổi dữ liệu khách thật với AIVA/CRS." : "Chưa trao đổi dữ liệu thật."),
      h("dl", { class: "kv" },
        h("dt", { text: "Trạng thái" }), h("dd", { text: en ? stText[en.status] : "Chưa đăng ký" }),
        h("dt", { text: "Văn bản GĐ duyệt" }), h("dd", { text: (en && en.approval_ref) || "—" }),
        h("dt", { text: "Dừng toàn hệ thống" }), h("dd", { text: lv.global_paused ? "Đang dừng" : "Không" }),
        en && en.pause_reason ? h("dt", { text: "Lý do dừng" }) : null, en && en.pause_reason ? h("dd", { text: en.pause_reason }) : null)];
    if (can("owner") && (!en || en.status === "revoked")) {
      const box = h("input", { type: "checkbox", id: "live-ack" });
      parts.push(h("p", { class: "small", text: lv.acknowledgement_text }),
        h("label", { class: "check-item ack", for: "live-ack" }, box, h("span", { text: "Tôi đã đọc và đồng ý" })),
        h("button", { class: "btn primary block", text: "Xác nhận đồng ý", onclick: () => { if (!box.checked) return toast("Hãy đánh dấu đã đọc.", "error"); liveAction("acknowledge", { confirm: true }); } }));
    }
    if (en && en.status === "active") {
      parts.push(h("button", { class: "btn danger block", text: "Tạm dừng kết nối live", onclick: () => { const reason = prompt("Lý do tạm dừng?"); if (reason) liveAction("pause", { reason }); } }));
    }
    if (can("owner") && en && en.status !== "revoked") {
      parts.push(h("button", { class: "btn ghost block", text: "Thu hồi xác nhận (xóa sự kiện chưa gửi)", onclick: () => { if (confirm("Thu hồi xác nhận? Sự kiện thật chưa gửi sẽ bị hủy.")) liveAction("revoke", { reason: "Chủ tài khoản thu hồi trong app" }); } }));
    }
    parts.push(h("h3", { text: "Rà soát trước khi live " + (lv.review.passed ? "— đạt" : "— chưa đạt") }), h("ul", { class: "stack plain" }, checks),
      h("p", { class: "muted small", text: "Kích hoạt và mở lại sau khi dừng do bộ phận vận hành thực hiện sau khi rà soát đạt và có văn bản Giám đốc phê duyệt." }));
    return h("div", { class: "card" }, ...parts);
  }

  async function viewSettingsAIVA() {
    current = { live: (ev) => { if (ev.type === "aiva.outbox_dead") viewSettingsAIVA(); } };
    await page("Tích hợp AIVA", async () => {
      const [st, outbox, logs, lv] = await Promise.all([api("/api/integrations/aiva/status/"), api("/api/integrations/aiva/outbox/?page_size=20"), api("/api/integrations/aiva/exchanges/?page_size=20"), can("admin") ? api("/api/integrations/aiva/live/") : Promise.resolve(null)]);
      const modeText = { off: "Tắt — không trao đổi dữ liệu", sandbox: "Sandbox — chỉ dữ liệu demo", live: "Live — dữ liệu thật" }[st.mode];
      const rows = outbox.results.map((o) => h("tr", {},
        h("td", { text: o.event_type }), h("td", {}, chip(label("outbox", o.status), { sent: "ok", dead: "danger", failed: "warn" }[o.status] || "")),
        h("td", { text: String(o.attempts) }), h("td", { text: fmtTime(o.created_at) }),
        h("td", {}, can("admin") && (o.status === "dead" || o.status === "failed") ? h("button", { class: "btn small", onclick: async () => { try { await api(`/api/integrations/aiva/outbox/${o.id}/retry/`, { method: "POST" }); toast("Đã xếp lại để gửi."); viewSettingsAIVA(); } catch (e) { toast(e.message, "error"); } }, text: "Gửi lại" }) : null)));
      const logRows = logs.results.map((l) => h("tr", {},
        h("td", { text: l.direction === "inbound" ? "AIVA → Zalo AI" : "Zalo AI → AIVA" }), h("td", { text: l.event_type }),
        h("td", {}, chip(l.success ? "OK" : "Lỗi", l.success ? "ok" : "danger")), h("td", { class: "small", text: l.detail }), h("td", { text: fmtTime(l.created_at) })));
      return h("div", { class: "stack" },
        h("div", { class: "banner " + (st.mode === "off" ? "info" : st.mode === "sandbox" ? "warn" : "danger") }, h("strong", { text: "Chế độ: " }), modeText),
        h("div", { class: "card" }, h("dl", { class: "kv" },
          h("dt", { text: "Mã tenant bên CRS" }), h("dd", { text: st.tenant_ref || "Chưa đặt (cần để kết nối)" }),
          h("dt", { text: "Dữ liệu được gửi" }), h("dd", { text: st.allowed_data_origins.length ? st.allowed_data_origins.join(", ") : "không" }),
          h("dt", { text: "Kênh gửi" }), h("dd", { text: st.client === "mock" ? "Giả lập (chưa có AIVA)" : "HTTP ký HMAC" }),
          h("dt", { text: "Live đã duyệt" }), h("dd", { text: st.live_approved ? "Có" : "Chưa" })),
          h("div", { class: "row field" }, Object.entries(st.outbox).map(([k, v]) => chip(label("outbox", k) + ": " + v, k === "dead" && v ? "danger" : "")))),
        lv ? liveCard(lv) : null,
        h("div", { class: "card" }, h("h2", { text: "Sự kiện gửi AIVA gần đây" }), rows.length ? h("div", { class: "table-wrap" }, h("table", { class: "simple" }, h("thead", {}, h("tr", {}, ["Sự kiện", "Trạng thái", "Lần thử", "Lúc", ""].map((t) => h("th", { text: t })))), h("tbody", {}, rows))) : empty("Chưa có sự kiện.")),
        h("div", { class: "card" }, h("h2", { text: "Nhật ký trao đổi" }), logRows.length ? h("div", { class: "table-wrap" }, h("table", { class: "simple" }, h("thead", {}, h("tr", {}, ["Chiều", "Loại", "Kết quả", "Chi tiết", "Lúc"].map((t) => h("th", { text: t })))), h("tbody", {}, logRows))) : empty("Chưa có trao đổi.")),
        h("p", { class: "muted small", text: "Bật/tắt chế độ tích hợp bằng biến môi trường AIVA_INTEGRATION_MODE trên máy chủ. Chế độ live cần Giám đốc phê duyệt riêng." }));
    });
  }

  // Owner only; the owner account and yourself cannot be deleted (server enforces it too).
  const canDeleteUser = (u) => can("owner") && u.role !== "owner" && !(state.me && state.me.id === u.id);
  const deleteUserButton = (u, after) => canDeleteUser(u) ? h("button", { class: "btn small ghost danger-text", text: "Xóa", onclick: async () => {
    if (!confirm(`Xóa người dùng “${u.username}”?\n\nNgười này sẽ không đăng nhập được nữa. Hội thoại và lịch sử thao tác vẫn được giữ.`)) return;
    try { await api(`/api/users/${u.id}/`, { method: "DELETE" }); toast("Đã xóa người dùng."); after(); }
    catch (e) { toast(e.message, "error"); }
  } }) : null;

  async function viewSettingsAccount() {
    current = null;
    await page("Tài khoản & người dùng", async () => {
      const [tenant, users, plan, catalog, billing, orders] = await Promise.all([
        api("/api/tenant/"),
        can("admin") ? api("/api/users/") : Promise.resolve({ results: [] }),
        api("/api/plan/"),
        loadPlans().catch(() => ({ plans: [] })),
        api("/api/billing/status/").catch(() => ({ online_payment: false })),
        can("admin") ? api("/api/billing/orders/").catch(() => ({ results: [] })) : Promise.resolve({ results: [] }),
      ]);
      const name = h("input", { id: "tenant_name", value: tenant.name, disabled: can("owner") ? null : true });
      const ref = h("input", { id: "external_ref", value: tenant.external_ref || "", disabled: can("owner") ? null : true });
      const save = h("button", { class: "btn primary block", text: "Lưu" });
      save.addEventListener("click", async () => {
        try { state.tenant = await api("/api/tenant/", { method: "PATCH", body: { name: name.value, external_ref: ref.value } }); toast("Đã lưu."); } catch (e) { toast(e.message, "error"); }
      });
      const tierLabel = { basic: "Base", pro: "Pro", enterprise: "Enterprise" };
      const order = ["basic", "pro", "enterprise"];
      const online = !!billing.online_payment;
      const upgradeCards = catalog.plans.filter((p) => order.indexOf(p.code) > order.indexOf(plan.tier)).map((p) => {
        const requested = plan.requested_tier === p.code;
        if (online) return planCard(p, { action: can("owner") ? h("a", { class: "btn block primary", href: "#/checkout/" + p.code, text: "Nâng cấp ngay" }) : null });
        const btn = can("owner") ? h("button", { class: "btn block" + (requested ? "" : " primary"), text: requested ? "Đã gửi yêu cầu, gửi lại" : "Yêu cầu nâng cấp lên " + p.name }) : null;
        if (btn) btn.addEventListener("click", async () => {
          btn.disabled = true;
          try { const r = await api("/api/plan/upgrade-request/", { method: "POST", body: { tier: p.code } }); toast(r.detail); viewSettingsAccount(); }
          catch (e) { toast(e.message, "error"); btn.disabled = false; }
        });
        return planCard(p, { badge: requested ? "Đang chờ liên hệ" : null, badgeKind: "warn", action: btn });
      });
      const usageBar = (used, max, label) => {
        const pct = max ? Math.min(100, Math.round((used / max) * 100)) : 0;
        const warn = pct >= 80;
        const bar = h("div", { class: "track" }, h("div", { class: "fill" + (warn ? " warn" : "") }));
        bar.querySelector(".fill").style.width = pct + "%";
        return h("div", { class: "bar-row" }, h("span", { class: "ellipsis", text: label }), bar, h("span", { class: "num", text: used + "/" + (max || "∞") }));
      };
      return h("div", { class: "stack" },
        h("div", { class: "card" }, h("h2", { text: "Tài khoản" }), field("Tên", name), field("Mã tenant bên CRS (external_ref)", ref),
          can("owner") ? save : h("p", { class: "muted small", text: "Chỉ chủ tài khoản được sửa." })),
        h("div", { class: "card" }, h("h2", { text: "Gói dịch vụ" }),
          h("div", { class: "row" }, h("strong", { text: tierLabel[plan.tier] || plan.tier }), chip(((catalog.plans.find((p) => p.code === plan.tier) || {}).price_label) || (plan.tier === "basic" ? "Miễn phí" : ""), plan.tier === "basic" ? "" : "ok"),
            plan.requested_tier && !online ? chip("Đã yêu cầu nâng cấp: " + (tierLabel[plan.requested_tier] || plan.requested_tier), "warn") : null),
          billing.paid_until ? h("p", { class: "small" }, h("span", { class: "muted", text: "Có hiệu lực đến: " }), h("strong", { text: new Date(billing.paid_until).toLocaleDateString("vi-VN") }),
            online && can("owner") && plan.tier !== "basic" ? h("a", { class: "btn small", style: "margin-left:8px", href: "#/checkout/" + plan.tier, text: "Gia hạn" }) : null) : null,
          h("div", { class: "bars", style: null }, Object.entries({ channels: "Kênh", users: "Người dùng", contacts: "Liên hệ" }).map(([k, lbl]) => usageBar(plan.usage[k] || 0, plan.limits["max_" + k], lbl)))),
        upgradeCards.length ? h("div", { class: "card stack" }, h("h2", { text: "Nâng cấp gói" }),
          h("div", { class: "plan-grid" }, upgradeCards), paymentNote(online),
          !online && billing.reason && billing.reason.indexOf("chạy thử") >= 0 ? h("p", { class: "muted small", text: billing.reason }) : null,
          h("a", { class: "small", href: "#/pricing", text: "Xem bảng giá đầy đủ" })) : null,
        orders.results.length ? h("div", { class: "card" }, h("h2", { text: "Lịch sử thanh toán" }), paymentTable(orders.results)) : null,
        users.results.length ? h("div", { class: "card" }, h("h2", { text: "Người dùng" }), h("div", { class: "list" }, users.results.map((u) => h("div", { class: "row small" },
          h("strong", { class: "grow", text: u.username }), chip(label("role", u.role)), u.staff_ref ? chip("NV " + u.staff_ref, "info") : null, u.is_active ? null : chip("Đã khóa", "danger"), deleteUserButton(u, viewSettingsAccount))))) : null);
    });
  }

  // --- Online payment (OnePay) ----------------------------------------------------------
  const ORDER_STATUS = { pending: ["Chờ thanh toán", "warn"], paid: ["Đã thanh toán", "ok"], failed: ["Không thành công", "danger"], expired: ["Hết hạn", ""] };
  const TIER_NAME = { basic: "Base", pro: "Pro", enterprise: "Enterprise" };
  const PAY_METHODS = ["Thẻ ATM / Tài khoản ngân hàng nội địa (mọi ngân hàng Việt Nam)", "Thẻ tín dụng / ghi nợ VISA, Mastercard, JCB", "Apple Pay", "Google Pay", "Samsung Pay", "Quét mã QR bằng ứng dụng ngân hàng / ví"];
  const paymentTable = (rows) => h("div", { class: "table-wrap" }, h("table", { class: "simple" },
    h("thead", {}, h("tr", {}, ["Mã đơn", "Gói", "Số tiền", "Trạng thái", "Lúc"].map((t) => h("th", { text: t })))),
    h("tbody", {}, rows.map((o) => h("tr", {},
      h("td", {}, h("a", { href: "#/billing/result/" + o.order_code, text: o.order_code }), o.sandbox ? h("div", {}, chip("thử nghiệm", "info")) : null),
      h("td", { text: (TIER_NAME[o.tier] || o.tier) + " · " + o.months + " tháng" }),
      h("td", { text: fmtVnd(o.amount_vnd) }),
      h("td", {}, chip(...(ORDER_STATUS[o.status] || [o.status, ""]))),
      h("td", { text: fmtTime(o.paid_at || o.created_at) }))))));

  async function viewCheckout(tier) {
    current = null;
    await page("Thanh toán", async () => {
      const [cfg, billing] = await Promise.all([loadPlans(), api("/api/billing/status/")]);
      const plan = cfg.plans.find((p) => p.code === tier);
      if (!plan || !plan.price_vnd) return h("div", { class: "card" }, h("p", { text: "Gói không hợp lệ." }), h("a", { href: "#/pricing", text: "← Bảng giá" }));
      if (!can("owner")) return h("div", { class: "banner warn", text: "Chỉ chủ tài khoản được thanh toán nâng cấp gói." });
      if (!billing.online_payment) return h("div", { class: "card stack" }, h("p", { text: billing.reason || "Chưa hỗ trợ thanh toán trực tuyến." }), h("a", { class: "btn", href: "#/settings/account", text: "Gửi yêu cầu nâng cấp" }));
      const months = select("co_months", Object.fromEntries(billing.month_options.map((m) => [String(m), m + " tháng"])), "1");
      const total = h("strong", { class: "plan-price", text: fmtVnd(plan.price_vnd) });
      months.addEventListener("change", () => { total.textContent = fmtVnd(plan.price_vnd * Number(months.value)); });
      const err = h("div", { class: "banner danger small hidden" });
      const btn = h("button", { class: "btn primary block", text: "Thanh toán qua OnePay" });
      btn.addEventListener("click", async () => {
        btn.disabled = true; err.classList.add("hidden");
        try {
          const r = await api("/api/billing/checkout/", { method: "POST", body: { tier, months: Number(months.value) } });
          btn.textContent = "Đang chuyển sang cổng thanh toán…";
          location.href = r.redirect_url;
        } catch (e) { err.textContent = e.message; err.classList.remove("hidden"); btn.disabled = false; }
      });
      return h("div", { class: "stack" },
        billing.sandbox ? h("div", { class: "banner warn small", text: "Cổng thanh toán đang ở chế độ THỬ NGHIỆM (sandbox OnePay): dùng thẻ test, không trừ tiền thật." }) : null,
        h("div", { class: "card stack" }, h("h2", { text: "Thông tin đơn hàng" }),
          h("dl", { class: "kv" },
            h("dt", { text: "Gói" }), h("dd", { text: plan.name + " · " + plan.price_label }),
            h("dt", { text: "Doanh nghiệp" }), h("dd", { text: state.tenant ? state.tenant.name : "" })),
          field("Thời hạn", months),
          h("div", { class: "row spread" }, h("span", { class: "muted", text: "Số tiền thanh toán" }), total),
          err, btn,
          h("p", { class: "muted small", text: "Bạn sẽ được chuyển sang trang thanh toán bảo mật của OnePay. Chúng tôi không lưu thông tin thẻ của bạn." })),
        h("div", { class: "card" }, h("h2", { text: "Phương thức thanh toán hỗ trợ" }), h("ul", { class: "plan-features" }, PAY_METHODS.map((t) => h("li", { text: t })))),
        h("a", { class: "small", href: "#/pricing", text: "← Quay lại bảng giá" }));
    });
  }

  async function viewBillingResult(code) {
    current = null;
    await page("Kết quả thanh toán", async () => {
      if (code === "invalid") return h("div", { class: "card stack" }, h("div", { class: "banner danger", text: "Không xác thực được kết quả thanh toán. Nếu tài khoản đã bị trừ tiền, vui lòng liên hệ chúng tôi kèm thời điểm thanh toán." }), h("a", { class: "btn", href: "#/settings/account", text: "Về trang Tài khoản" }));
      let o = await api("/api/billing/orders/" + encodeURIComponent(code) + "/");
      for (let i = 0; i < 5 && o.status === "pending"; i++) { await new Promise((r) => setTimeout(r, 3000)); o = await api("/api/billing/orders/" + encodeURIComponent(code) + "/"); }
      if (o.status === "paid") { try { state.tenant = await api("/api/tenant/"); } catch (e) { /* keep old */ } }
      const [text, kind] = ORDER_STATUS[o.status] || [o.status, ""];
      return h("div", { class: "card stack" },
        h("div", { class: "banner " + (o.status === "paid" ? "ok" : o.status === "pending" ? "warn" : "danger") },
          h("strong", { text: o.status === "paid" ? "Thanh toán thành công! " : o.status === "pending" ? "Đang chờ xác nhận từ OnePay. " : "Thanh toán không thành công. " }),
          o.status === "paid" ? "Gói " + (TIER_NAME[o.tier] || o.tier) + " đã được kích hoạt." : o.response_message || ""),
        h("dl", { class: "kv" },
          h("dt", { text: "Mã đơn hàng" }), h("dd", { text: o.order_code }),
          h("dt", { text: "Gói" }), h("dd", { text: (TIER_NAME[o.tier] || o.tier) + " · " + o.months + " tháng" }),
          h("dt", { text: "Số tiền" }), h("dd", { text: fmtVnd(o.amount_vnd) }),
          h("dt", { text: "Trạng thái" }), h("dd", {}, chip(text, kind), o.sandbox ? chip("thử nghiệm", "info") : null),
          o.provider_txn_no ? h("dt", { text: "Mã giao dịch OnePay" }) : null, o.provider_txn_no ? h("dd", { text: o.provider_txn_no }) : null,
          o.period_end ? h("dt", { text: "Hiệu lực đến" }) : null, o.period_end ? h("dd", { text: new Date(o.period_end).toLocaleDateString("vi-VN") }) : null),
        h("div", { class: "row" },
          o.status === "paid" ? null : h("a", { class: "btn primary", href: "#/checkout/" + o.tier, text: "Thử thanh toán lại" }),
          h("a", { class: "btn", href: "#/settings/account", text: "Về trang Tài khoản" })));
    });
  }

  async function viewOperator() {
    current = null;
    await page("Operator Console", async () => {
      const data = await api("/api/operator/tenants/");
      const rows = (data.results || []);

      // Create tenant form
      const inTenant = h("input", { id: "op_tenant_name", type: "text", placeholder: "VD: Công ty ABC" });
      const inUser = h("input", { id: "op_username", type: "text", placeholder: "VD: abc_owner" });
      const inEmail = h("input", { id: "op_email", type: "email", placeholder: "owner@example.com (tuỳ chọn)" });
      const inPass = h("input", { id: "op_password", type: "password", placeholder: "Tối thiểu 8 ký tự" });
      const selTier = select("op_tier", { basic: "Base (miễn phí)", pro: "Pro", enterprise: "Enterprise" }, "basic");
      const tierCell = (t) => {
        const sel = select("tier_" + t.id, { basic: "Base", pro: "Pro", enterprise: "Enterprise" }, t.tier, { "aria-label": "Gói của " + t.name });
        sel.addEventListener("change", async () => {
          if (!confirm(`Đổi gói của “${t.name}” sang ${sel.options[sel.selectedIndex].text}?\n\nChỉ đổi sau khi đã xác nhận thanh toán.`)) { sel.value = t.tier; return; }
          try { await api(`/api/operator/tenants/${t.id}/`, { method: "PATCH", body: { tier: sel.value } }); toast("Đã đổi gói."); viewOperator(); }
          catch (e) { toast(e.message, "error"); sel.value = t.tier; }
        });
        return h("td", {}, sel, t.requested_tier ? h("div", {}, chip("Yêu cầu: " + ({ pro: "Pro", enterprise: "Enterprise" }[t.requested_tier] || t.requested_tier), "warn")) : null,
          t.self_signup ? h("div", { class: "muted small", text: "Tự đăng ký" }) : null);
      };
      // Disable = soft: users cannot log in and the AI stops replying, data and Zalo sessions are kept.
      const setActive = async (t, active) => {
        const msg = active
          ? `Kích hoạt lại “${t.name}”?\n\nNgười dùng đăng nhập lại được và AI tiếp tục tự trả lời.`
          : `Vô hiệu hóa “${t.name}”?\n\nNgười dùng của tenant này không đăng nhập được và AI ngừng tự trả lời ngay. Dữ liệu và kết nối Zalo được giữ nguyên, có thể kích hoạt lại bất cứ lúc nào.`;
        if (!confirm(msg)) return;
        try { await api(`/api/operator/tenants/${t.id}/`, { method: "PATCH", body: { is_active: active } }); toast(active ? "Đã kích hoạt lại " + t.name + "." : "Đã vô hiệu hóa " + t.name + "."); viewOperator(); }
        catch (e) { toast(e.message, "error"); }
      };
      // Delete = permanent: the tenant with all users, channels, contacts and conversations.
      const deleteTenant = async (t) => {
        if (!confirm(`XÓA HẲN tenant “${t.name}”?\n\nToàn bộ dữ liệu sẽ bị xóa vĩnh viễn và KHÔNG khôi phục được: ${t.users} người dùng, ${t.channels} kênh Zalo (phiên Zalo sẽ bị dừng), liên hệ, hội thoại, tin nhắn.\n\nNếu chỉ muốn tạm dừng, hãy bấm "Vô hiệu hóa".`)) return;
        const typed = prompt(`Để xác nhận, gõ lại đúng tên tenant: ${t.name}`, "");
        if (typed === null) return;
        if (typed.trim() !== t.name.trim()) { toast("Tên tenant không khớp, chưa xóa.", "error"); return; }
        try { await api(`/api/operator/tenants/${t.id}/`, { method: "DELETE", body: { confirm_name: typed.trim() } }); toast("Đã xóa tenant " + t.name + "."); viewOperator(); }
        catch (e) { toast(e.message, "error"); }
      };
      const actionsCell = (t) => t.protected
        ? h("td", { class: "muted small", text: "Tài khoản quản trị" })
        : h("td", {}, h("div", { class: "row" },
            t.is_active
              ? h("button", { class: "btn small ghost", text: "Vô hiệu hóa", "aria-label": "Vô hiệu hóa " + t.name, onclick: () => setActive(t, false) })
              : h("button", { class: "btn small", text: "Kích hoạt lại", "aria-label": "Kích hoạt lại " + t.name, onclick: () => setActive(t, true) }),
            h("button", { class: "btn small ghost danger-text", text: "Xóa", "aria-label": "Xóa hẳn " + t.name, onclick: () => deleteTenant(t) })));
      const createBtn = h("button", { class: "btn primary", text: "Tạo tenant & tài khoản" });
      const createForm = h("form", { class: "stack" },
        field("Tên tổ chức / doanh nghiệp", inTenant),
        field("Tên đăng nhập chủ tài khoản", inUser),
        field("Email (tuỳ chọn)", inEmail),
        field("Mật khẩu tạm thời", inPass),
        field("Gói dịch vụ", selTier),
        createBtn);
      createForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        createBtn.disabled = true;
        try {
          const body = {
            tenant_name: inTenant.value,
            username: inUser.value,
            email: inEmail.value,
            password: inPass.value,
            tier: selTier.value,
          };
          const r = await api("/api/operator/tenants/", { method: "POST", body });
          toast(`Đã tạo tenant "${r.name}" — tài khoản: ${r.owner_username}`);
          viewOperator();
        } catch (e) { toast(e.message, "error"); createBtn.disabled = false; }
      });

      const payments = await operatorPayments();
      return h("div", { class: "stack" },
        h("div", { class: "card" },
          h("h2", { text: "Tạo tenant mới" }),
          h("p", { class: "muted small", text: "Khởi tạo tổ chức mới và tài khoản chủ sở hữu (owner) của họ." }),
          createForm),
        h("div", { class: "card" },
          h("h2", { text: "Danh sách tenants" }),
          h("p", { class: "muted small", text: "Hiển thị " + rows.length + "/" + data.count + " tenants." }),
          h("div", { class: "table-wrap" },
            h("table", { class: "data-table" },
              h("thead", {}, h("tr", {}, h("th", { text: "Tên" }), h("th", { text: "Gói" }), h("th", { text: "Kênh" }), h("th", { text: "Users" }), h("th", { text: "Ngày tạo" }), h("th", { text: "Trạng thái" }), h("th", { text: "Thao tác" }))),
              h("tbody", {}, ...rows.map((t) => h("tr", {},
                h("td", {}, h("strong", { text: t.name }), h("br", {}), h("span", { class: "muted small", text: "/" + t.slug })),
                tierCell(t),
                h("td", { text: t.channels }), h("td", { text: t.users }),
                h("td", { class: "muted small", text: t.created_at ? t.created_at.slice(0, 10) : "" }),
                h("td", {}, t.is_active ? chip("Active", "ok") : chip("Đã vô hiệu hóa", "danger")),
                actionsCell(t)))))),
        payments));
    });
  }

  // Operator Console › Thanh toán: read-only list of every tenant's payment orders.
  const PAY_STATUS = { pending: ["Chờ thanh toán", "warn"], paid: ["Đã thanh toán", "ok"], failed: ["Không thành công", "danger"], expired: ["Hết hạn", ""] };
  const fmtVND = (n) => fmtNum(n) + " ₫";
  async function operatorPayments() {
    const statusSel = select("op_pay_status", { "": "Tất cả trạng thái", pending: "Chờ thanh toán", paid: "Đã thanh toán", failed: "Không thành công", expired: "Hết hạn" }, "", { "aria-label": "Lọc theo trạng thái" });
    const search = h("input", { type: "search", id: "op_pay_q", placeholder: "Tìm mã đơn, mã giao dịch, tên tenant", "aria-label": "Tìm đơn thanh toán" });
    const summary = h("p", { class: "muted small" });
    const body = h("div", {});
    const row = (o) => h("tr", {},
      h("td", {}, h("strong", { class: "mono", text: o.order_code }), h("div", { class: "muted small", text: fmtTime(o.created_at) }), o.sandbox ? chip("sandbox", "info") : null),
      h("td", {}, h("span", { text: o.tenant_name }), h("div", { class: "muted small", text: "/" + o.tenant_slug + (o.created_by ? " · " + o.created_by : "") })),
      h("td", { text: (TIER_NAME[o.tier] || o.tier) + " · " + o.months + " tháng" }),
      h("td", { class: "num", text: fmtVND(o.amount_vnd) }),
      h("td", {}, chip(...(PAY_STATUS[o.status] || [o.status, ""])), o.response_code && o.status !== "paid" ? h("div", { class: "muted small", text: "Mã " + o.response_code + (o.response_message ? ": " + o.response_message : "") }) : null),
      h("td", { class: "mono small", text: o.provider_txn_no || "—" }),
      h("td", { class: "small", text: o.period_end ? new Date(o.period_end).toLocaleDateString("vi-VN") : "—" }));
    let seq = 0;
    const load = async () => {
      const mine = ++seq;
      const params = new URLSearchParams({ page_size: "100" });
      if (statusSel.value) params.set("status", statusSel.value);
      if (search.value.trim()) params.set("q", search.value.trim());
      let data;
      try { data = await api("/api/operator/payments/?" + params); } catch (e) { if (mine === seq) body.replaceChildren(errorBox(e)); return; }
      if (mine !== seq) return;
      const sm = data.summary || {};
      summary.textContent = `Tổng ${fmtNum(sm.total)} đơn · ${fmtNum(sm.paid)} đã thanh toán · ${fmtNum(sm.pending)} chờ thanh toán · Doanh thu thật (không tính sandbox): ${fmtVND(sm.paid_live_vnd)}. Đang hiển thị ${data.results.length}/${data.count}.`;
      body.replaceChildren(data.results.length ? h("div", { class: "table-wrap" }, h("table", { class: "data-table" },
        h("thead", {}, h("tr", {}, h("th", { text: "Mã đơn" }), h("th", { text: "Tài khoản" }), h("th", { text: "Gói" }), h("th", { text: "Số tiền" }), h("th", { text: "Trạng thái" }), h("th", { text: "Mã GD OnePay" }), h("th", { text: "Hiệu lực đến" }))),
        h("tbody", {}, ...data.results.map(row)))) : empty("Chưa có đơn thanh toán nào."));
    };
    statusSel.addEventListener("change", load);
    search.addEventListener("input", debounce(load, 300));
    await load();
    return h("div", { class: "card stack", id: "op-payments" },
      h("h2", { text: "Thanh toán" }),
      h("p", { class: "muted small", text: "Đơn thanh toán của tất cả tài khoản. Chỉ xem, không sửa. Hệ thống không lưu thông tin thẻ (thẻ nhập trên trang OnePay)." }),
      h("div", { class: "row" }, statusSel, h("div", { class: "grow" }, search)),
      summary, body);
  }

  // --- KPI và hiệu quả (bộ não V4.4 mục 11-12) ----------------------------------------
  // Only measures. Switching it on or off never changes how the AI replies, and no label
  // here can stop the AI: "Chưa đạt" is information only.
  const KPI_STATUS = { met: ["Đạt", "ok"], not_met: ["Chưa đạt", "warn"], insufficient: ["Chưa đủ dữ liệu", ""] };
  const fmtKPI = (v, unit) => (v === null || v === undefined ? "—" : unit === "score" ? Number(v).toFixed(1).replace(".", ",") : Math.round(v * 100) + "%");
  const weekLabel = (iso) => { const d = new Date(iso + "T00:00:00"); const e = new Date(d.getTime() + 6 * 864e5); const f = (x) => String(x.getDate()).padStart(2, "0") + "/" + String(x.getMonth() + 1).padStart(2, "0"); return f(d) + " – " + f(e); };

  function kpiSpark(values, unit) {
    const W = 96, H = 28, n = values.length;
    const nums = values.map((v) => (v === null || v === undefined ? null : Number(v)));
    const known = nums.filter((v) => v !== null);
    const svg = s("svg", { class: "spark", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Xu hướng 4 tuần: " + values.map((v) => fmtKPI(v, unit)).join(", ") });
    if (!known.length) { svg.append(s("line", { x1: 2, x2: W - 2, y1: H / 2, y2: H / 2, "stroke-dasharray": "3 3" })); return svg; }
    const max = Math.max(...known, unit === "score" ? 5 : 1), min = Math.min(...known, 0);
    const xOf = (i) => 4 + (i * (W - 8)) / Math.max(1, n - 1);
    const yOf = (v) => H - 4 - ((H - 8) * (v - min)) / Math.max(1e-9, max - min);
    const pts = nums.map((v, i) => (v === null ? null : `${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`)).filter(Boolean).join(" ");
    svg.append(s("polyline", { points: pts, fill: "none", "stroke-width": "2", "stroke-linejoin": "round" }));
    nums.forEach((v, i) => { if (v !== null) svg.append(s("circle", { cx: xOf(i).toFixed(1), cy: yOf(v).toFixed(1), r: "2.5" })); });
    return svg;
  }

  async function viewSettingsKPI(weekParam) {
    current = null;
    await page("KPI và hiệu quả", async () => {
      if (!can("owner")) return h("div", { class: "card" }, h("p", { text: "Chỉ chủ tài khoản xem được trang này." }));
      const q = weekParam ? "?week=" + weekParam : "";
      const data = await api("/api/kpi/" + q);
      const reload = () => viewSettingsKPI(weekParam);
      const patch = async (body, msg) => {
        try { await api("/api/kpi/" + q, { method: "PATCH", body }); if (msg) toast(msg); reload(); }
        catch (e) { toast(e.message, "error"); reload(); }
      };

      // Status bar: switch, week, pilot groups.
      const sw = h("input", { type: "checkbox", id: "kpi_enabled", checked: data.enabled ? true : null });
      sw.addEventListener("change", () => patch({ enabled: sw.checked }, sw.checked ? "Đã bật Theo dõi KPI. Số liệu được ghi từ bây giờ." : "Đã tắt Theo dõi KPI. Số liệu đã ghi vẫn được giữ."));
      const principle = h("p", { class: "muted small", text: "KPI chỉ đo hiệu quả. Bật hay tắt không làm thay đổi cách AI trả lời. Chỉ số chưa đạt thì AI vẫn chạy bình thường, không dừng ứng dụng." });
      const statusBar = h("div", { class: "card stack" },
        h("label", { class: "check", for: "kpi_enabled" }, sw, h("strong", { text: "Theo dõi KPI" })),
        principle);
      if (!data.enabled) {
        return h("div", { class: "stack" }, statusBar,
          h("div", { class: "card stack" }, h("h2", { text: "Đang tắt" }),
            h("p", { class: "small", text: "Khi bật, hệ thống ghi số liệu từ thời điểm bật, không tính lại dữ liệu cũ. Khi tắt, số liệu bị ẩn nhưng không bị xoá." }),
            data.tracking_since ? h("p", { class: "muted small", text: "Đã từng theo dõi từ " + fmtTime(data.tracking_since) + "." }) : null));
      }

      const weekSel = select("kpi_week", Object.fromEntries((data.weeks || []).map((w) => [w, "Tuần " + weekLabel(w)])), data.week_start, { "aria-label": "Tuần đang xem" });
      weekSel.addEventListener("change", () => { location.hash = "#/settings/kpi?week=" + weekSel.value; });
      const groupNote = h("p", { class: "muted small", text: "Nhóm A: kênh có AI trả lời. Nhóm B: kênh do người trả lời (đối chứng). Kênh chưa chọn nhóm được tính là nhóm A." });
      const groupRows = (data.channels || []).map((c) => {
        const sel = select("kpi_group_" + c.id, { A: "A (có AI)", B: "B (người làm)" }, c.group, { "aria-label": "Nhóm của kênh " + c.name });
        sel.addEventListener("change", () => {
          const groups = Object.fromEntries(data.channels.map((x) => [String(x.id), x.group]));
          groups[String(c.id)] = sel.value;
          patch({ channel_groups: groups }, "Đã đổi nhóm của kênh.");
        });
        return h("div", { class: "row spread" }, h("span", { class: "grow", text: c.name }), sel);
      });
      statusBar.append(field("Tuần đang xem", weekSel),
        h("div", { class: "stack" }, h("strong", { class: "small", text: "Nhóm thử nghiệm theo kênh" }), groupNote, ...(groupRows.length ? groupRows : [h("p", { class: "muted small", text: "Chưa có kênh Zalo nào." })])));

      // Six KPIs.
      const provisional = !data.thresholds_approved;
      const kpiTable = h("div", { class: "table-wrap" }, h("table", { class: "data-table kpi-table" },
        h("thead", {}, h("tr", {}, h("th", { text: "KPI" }), h("th", { text: "Nhóm A" }), h("th", { text: "Nhóm B" }), h("th", { text: "Ngưỡng" }), h("th", { text: "Trạng thái" }))),
        h("tbody", {}, ...data.kpis.map((k) => {
          const [label, kind] = KPI_STATUS[k.status] || KPI_STATUS.insufficient;
          const valueB = k.key === "owner_time_saved"
            ? (k.actions_per_conversation_b == null ? "—" : String(k.actions_per_conversation_b.toFixed(1)).replace(".", ",") + " thao tác/HT")
            : fmtKPI(k.value_b, k.unit);
          const valueA = k.key === "owner_time_saved" && k.actions_per_conversation_a != null
            ? fmtKPI(k.value_a, k.unit) + " · " + String(k.actions_per_conversation_a.toFixed(1)).replace(".", ",") + " thao tác/HT"
            : fmtKPI(k.value_a, k.unit);
          return h("tr", {},
            h("td", {}, h("strong", { text: k.name }), h("div", { class: "muted small", text: (k.group === "value" ? "Giá trị · " : "Chặn · ") + k.measure }), k.note ? h("div", { class: "muted small", text: k.note }) : null),
            h("td", { "data-label": "Nhóm A", text: valueA }), h("td", { "data-label": "Nhóm B", text: valueB }),
            h("td", { "data-label": "Ngưỡng" }, h("span", {}, h("span", { class: "small", text: k.threshold_text }), provisional ? h("span", {}, " ", chip("tạm", "info")) : null)),
            h("td", { "data-label": "Trạng thái" }, chip(label, kind)));
        }))));
      const kpiCard = h("div", { class: "card stack" },
        h("div", { class: "row spread" }, h("h2", { text: "Sáu KPI · tuần " + weekLabel(data.week_start) }), provisional ? chip("Ngưỡng tạm, chưa duyệt", "info") : chip("Ngưỡng chính thức", "ok")),
        !data.enough_sample ? h("div", { class: "banner info small", text: `Mỗi nhóm cần ít nhất ${data.min_sample} hội thoại trước khi đánh giá, nên các chỉ số đang ở trạng thái “Chưa đủ dữ liệu”.` }) : null,
        kpiTable,
        h("p", { class: "muted small", text: "“Chưa đạt” chỉ là thông tin: không tắt AI, không chặn trả lời, không gửi cảnh báo khẩn. Trang chỉ hiển thị số tổng hợp, không hiển thị nội dung tin nhắn của khách." }));

      // 4-week trend.
      const trend = data.trend || [];
      const trendCard = h("div", { class: "card stack" }, h("h2", { text: "Xu hướng 4 tuần (nhóm A)" }),
        h("div", { class: "table-wrap" }, h("table", { class: "data-table" },
          h("thead", {}, h("tr", {}, h("th", { text: "KPI" }), ...trend.map((t) => h("th", { text: weekLabel(t.week_start).split(" – ")[0] })), h("th", { text: "" }))),
          h("tbody", {}, ...data.kpis.map((k) => h("tr", {},
            h("td", { text: k.name }),
            ...trend.map((t) => h("td", { text: fmtKPI(t.values[k.key], k.unit) })),
            h("td", {}, kpiSpark(trend.map((t) => t.values[k.key]), k.unit))))))));

      // Sample size.
      const sm = data.sample || { A: {}, B: {} };
      const sampleCard = h("div", { class: "card stack" }, h("h2", { text: "Cỡ mẫu (số hội thoại)" }),
        h("div", { class: "kpis" },
          h("div", { class: "card kpi flat" }, h("div", { class: "value", text: fmtNum(sm.A.week) + " / " + fmtNum(sm.A.total) }), h("div", { class: "label", text: "Nhóm A: tuần này / tổng" })),
          h("div", { class: "card kpi flat" }, h("div", { class: "value", text: fmtNum(sm.B.week) + " / " + fmtNum(sm.B.total) }), h("div", { class: "label", text: "Nhóm B: tuần này / tổng" }))),
        h("p", { class: "muted small", text: `Tối thiểu ${data.min_sample} hội thoại mỗi nhóm. Dưới mức đó thì kéo dài thử nghiệm, chưa kết luận.` }));

      // Weekly report.
      const reportBox = h("div", { class: "stack" });
      const reportBtn = h("button", { class: "btn", text: "Xem báo cáo tuần" });
      reportBtn.addEventListener("click", async () => {
        reportBtn.disabled = true;
        try {
          const r = await api("/api/kpi/report/?week=" + data.week_start);
          const lines = r.kpis.map((k) => h("li", {}, h("strong", { text: k.name + ": " }), h("span", { text: fmtKPI(k.value_a, k.unit) + " (ngưỡng " + k.threshold_text + (r.thresholds_approved ? "" : ", tạm") + ") · " + (KPI_STATUS[k.status] || KPI_STATUS.insufficient)[0] })));
          reportBox.replaceChildren(h("div", { class: "card flat stack report" },
            h("h3", { text: "Báo cáo KPI tuần " + weekLabel(r.week_start) + " · " + r.tenant }),
            h("p", { class: "small", text: `Cỡ mẫu: nhóm A ${r.sample.A.week} hội thoại trong tuần (tổng ${r.sample.A.total}), nhóm B ${r.sample.B.week} (tổng ${r.sample.B.total}).` }),
            h("ul", { class: "small" }, ...lines),
            h("p", { class: "muted small", text: "Tạo lúc " + fmtTime(r.generated_at) + ". KPI chỉ đo hiệu quả, không dừng ứng dụng." }),
            h("button", { class: "btn small ghost", onclick: () => window.print(), text: "In / lưu PDF" })));
        } catch (e) { toast(e.message, "error"); }
        reportBtn.disabled = false;
      });
      const reportCard = h("div", { class: "card stack" }, h("div", { class: "row spread" }, h("h2", { text: "Báo cáo tuần" }), reportBtn), reportBox);

      // Thresholds (every change is logged with date and who changed it).
      const inputs = {};
      const thrFields = data.kpi_defs.map((d) => {
        const isScore = d.unit === "score";
        const val = data.thresholds[d.key];
        inputs[d.key] = h("input", { id: "thr_" + d.key, type: "number", step: isScore ? "0.1" : "1", min: "0", max: isScore ? "5" : "1000", value: isScore ? val : Math.round(val * 100) });
        return field(d.name + (isScore ? " (điểm)" : " (%)"), inputs[d.key]);
      });
      const saveThr = h("button", { class: "btn primary", text: "Lưu ngưỡng" });
      saveThr.addEventListener("click", () => {
        const body = {};
        data.kpi_defs.forEach((d) => { const v = Number(inputs[d.key].value); body[d.key] = d.unit === "score" ? v : v / 100; });
        patch({ thresholds: body }, "Đã lưu ngưỡng. Thay đổi được ghi vào nhật ký.");
      });
      const approve = h("button", { class: "btn ghost", text: provisional ? "Duyệt làm ngưỡng chính thức" : "Đưa về ngưỡng tạm" });
      approve.addEventListener("click", () => {
        if (provisional && !confirm("Duyệt các ngưỡng hiện tại làm ngưỡng chính thức?")) return;
        patch({ thresholds_approved: provisional }, provisional ? "Đã duyệt ngưỡng chính thức." : "Đã đưa về ngưỡng tạm.");
      });
      const thrCard = h("details", { class: "card" }, h("summary", {}, h("strong", { text: "Ngưỡng KPI" })),
        h("div", { class: "stack" },
          h("p", { class: "muted small", text: "Ngưỡng tạm, chốt sau tuần 2 từ số liệu thật. Mọi thay đổi được ghi nhật ký kèm ngày và người sửa." }),
          ...thrFields, h("div", { class: "row" }, saveThr, approve)));

      return h("div", { class: "stack" }, statusBar, kpiCard, trendCard, sampleCard, reportCard, thrCard);
    });
  }

  // --- Nhân viên (Staff management) --------------------------------------------------
  async function viewSettingsStaff() {
    current = null;
    await page("Nhân viên", async () => {
      const [users, invites] = await Promise.all([api("/api/users/"), api("/api/invites/")]);
      const staffRoles = ["team_lead", "staff", "viewer"];
      const userRows = users.results.map((u) => {
        const roleSelect = can("owner") && u.role !== "owner" ? select("role_" + u.id, Object.fromEntries(staffRoles.map((r) => [r, label("role", r)])), u.role) : null;
        if (roleSelect) roleSelect.addEventListener("change", async () => {
          try { await api(`/api/users/${u.id}/`, { method: "PATCH", body: { role: roleSelect.value } }); toast("Đã cập nhật vai trò."); } catch (e) { toast(e.message, "error"); roleSelect.value = u.role; }
        });
        return h("div", { class: "row small card flat" },
          h("strong", { class: "grow", text: u.username }),
          u.email ? h("span", { class: "muted small", text: u.email }) : null,
          roleSelect || chip(label("role", u.role)),
          u.is_active ? null : chip("Đã khóa", "danger"),
          deleteUserButton(u, viewSettingsStaff));
      });
      const inviteRows = invites.results.map((inv) => h("div", { class: "row small" },
        h("span", { class: "grow", text: inv.email || "(chưa gắn email)" }),
        chip(label("role", inv.role)),
        inv.is_valid ? chip("Còn hiệu lực", "ok") : chip("Đã dùng / hết hạn"),
        h("span", { class: "muted small", text: fmtTime(inv.expires_at) }),
        can("admin") && inv.is_valid ? h("button", { class: "btn small", onclick: () => { navigator.clipboard.writeText(inv.invite_url || "").then(() => toast("Đã copy link mời.")); }, text: "Copy link" }) : null,
        can("admin") ? h("button", { class: "btn small ghost", onclick: async () => { if (!confirm("Xóa lời mời này?")) return; try { await api(`/api/invites/${inv.id}/`, { method: "DELETE" }); viewSettingsStaff(); } catch (e) { toast(e.message, "error"); } }, text: "Xóa" }) : null));
      let createInvite = null;
      if (can("admin")) {
        const email = h("input", { id: "inv_email", type: "email", placeholder: "email@domain.com (không bắt buộc)" });
        const role = select("inv_role", { staff: "Nhân viên", team_lead: "Trưởng nhóm", viewer: "Chỉ xem" }, "staff");
        const btn = h("button", { class: "btn primary block", text: "Tạo link mời" });
        btn.addEventListener("click", async () => {
          try {
            const inv = await api("/api/invites/", { method: "POST", body: { email: email.value.trim(), role: role.value } });
            await navigator.clipboard.writeText(inv.invite_url || "").catch(() => {});
            toast("Đã tạo và copy link mời."); viewSettingsStaff();
          } catch (e) { toast(e.message, "error"); }
        });
        createInvite = h("div", { class: "card" }, h("h2", { text: "Mời nhân viên mới" }), field("Email (tùy chọn)", email), field("Vai trò", role), btn);
      }
      return h("div", { class: "stack" },
        h("div", { class: "card" }, h("h2", { text: "Người dùng hiện tại" }), userRows.length ? h("div", { class: "list" }, userRows) : empty("Chưa có người dùng.")),
        invites.results.length ? h("div", { class: "card" }, h("h2", { text: "Link mời đã tạo" }), h("div", { class: "stack" }, inviteRows)) : null,
        createInvite);
    });
  }

  async function viewSettingsAudit() {
    current = null;
    await page("Nhật ký hệ thống", async () => {
      const data = await api("/api/audit-log/?page_size=50");
      const rows = data.results.map((e) => h("tr", {},
        h("td", { class: "small muted", text: fmtTime(e.timestamp) }),
        h("td", {}, h("code", { class: "small", text: e.action })),
        h("td", { class: "small", text: e.username || "—" }),
        h("td", { class: "small muted", text: e.model_name + (e.object_id ? " #" + e.object_id : "") })));
      const table = h("div", { class: "table-wrap" }, h("table", { class: "simple" },
        h("thead", {}, h("tr", {}, ["Thời gian", "Hành động", "Người dùng", "Đối tượng"].map((t) => h("th", { text: t })))),
        h("tbody", {}, rows)));
      return h("div", { class: "stack" },
        h("div", { class: "card" }, h("h2", { text: "Lịch sử thao tác (50 mới nhất)" }), rows.length ? table : empty("Chưa có nhật ký.")));
    });
  }

  async function viewAcceptInvite(token) {
    current = null;
    let invite;
    try { invite = await fetch(`/api/auth/invite/${token}/`).then((r) => r.ok ? r.json() : Promise.reject(r)); }
    catch (e) { mount(h("div", { class: "login" }, h("div", { class: "card stack" }, h("h1", { text: "Liên kết không hợp lệ" }), h("p", { class: "muted", text: "Link mời đã được dùng hoặc đã hết hạn." })))); return; }
    const user = h("input", { id: "inv_username", autocomplete: "username", required: true, placeholder: "Tên đăng nhập" });
    const name = h("input", { id: "inv_name", placeholder: "Tên hiển thị (không bắt buộc)" });
    const pass = h("input", { id: "inv_password", type: "password", autocomplete: "new-password", required: true, placeholder: "Mật khẩu" });
    const btn = h("button", { class: "btn primary block", type: "submit", text: "Tạo tài khoản" });
    const err = h("div", { class: "banner danger small hidden" });
    const form = h("form", { class: "stack" }, field("Tên đăng nhập", user), field("Tên hiển thị", name), field("Mật khẩu (tối thiểu 8 ký tự)", pass), err, btn);
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); btn.disabled = true; err.classList.add("hidden");
      try {
        const res = await fetch(`/api/auth/invite/${token}/`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: user.value, first_name: name.value, password: pass.value }) });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) { err.textContent = apiMessage(data) || "Lỗi tạo tài khoản."; err.classList.remove("hidden"); btn.disabled = false; return; }
        state.access = data.access; state.refresh = data.refresh; store.set("zai.refresh", data.refresh);
        await boot();
      } catch (e) { err.textContent = e.message; err.classList.remove("hidden"); btn.disabled = false; }
    });
    mount(h("div", { class: "login" }, h("div", { class: "card stack" },
      h("h1", { text: "Tạo tài khoản nhân viên" }),
      h("p", { class: "muted", text: "Bạn được mời vào " + invite.tenant_name + " với vai trò " + label("role", invite.role) + (invite.email ? " (" + invite.email + ")" : "") + "." }),
      form)));
  }

  // --- Login ---------------------------------------------------------------------------
  function viewLogin(errorText) {
    current = null;
    const user = h("input", { id: "username", autocomplete: "username", required: true });
    const pass = h("input", { id: "password", type: "password", autocomplete: "current-password", required: true });
    const btn = h("button", { class: "btn primary block", type: "submit", text: "Đăng nhập" });
    const err = h("div", { class: "banner danger small" + (errorText ? "" : " hidden"), text: errorText || "" });
    const form = h("form", { class: "stack" }, field("Tên đăng nhập", user), field("Mật khẩu", pass), err, btn);
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      btn.disabled = true;
      try {
        const res = await fetch("/api/auth/login/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: user.value, password: pass.value }) });
        const data = await res.json().catch(() => ({}));
        if (res.status === 403 && data.code === "email_not_verified") { btn.disabled = false; viewCheckEmail(data.email, data.detail); return; }
        if (!res.ok) throw new Error(res.status === 401 ? "Sai tên đăng nhập hoặc mật khẩu." : apiMessage(data));
        state.access = data.access; state.refresh = data.refresh; store.set("zai.refresh", data.refresh);
        await boot();
      } catch (e) {
        err.textContent = e.message; err.classList.remove("hidden"); btn.disabled = false;
      }
    });
    const logo = h("img", { class: "logo", src: document.querySelector("link[rel=icon]").href, alt: "" });
    const forgot = h("a", { class: "small", href: "#/forgot-password", text: "Quên mật khẩu?" });
    // Shown only when public signup is open (SELF_SIGNUP_ENABLED).
    const signupBox = h("div", { class: "stack signup-cta hidden" },
      h("div", { class: "divider small muted", text: "Chưa có tài khoản?" }),
      h("a", { id: "btn_register", class: "btn block", href: "#/register", text: "Đăng ký" }),
      h("a", { class: "small center-link pricing-link", href: "#/pricing" },
        h("span", { text: "Xem bảng giá:" }),
        h("span", { class: "pricing-link-plans" },
          h("span", { text: "Base miễn phí" }),
          h("span", { "aria-hidden": "true", text: "|" }),
          h("span", { text: "Pro" }),
          h("span", { "aria-hidden": "true", text: "|" }),
          h("span", { text: "Enterprise" }))));
    loadPlans().then((cfg) => { if (cfg.signup_enabled) signupBox.classList.remove("hidden"); }).catch(() => {});
    mount(h("div", { class: "login" }, h("div", { class: "card stack" }, logo, h("h1", { text: "Trợ lý Zalo AI" }), h("p", { class: "muted", text: "Đăng nhập để quản lý trợ lý trả lời tin nhắn." }), form, forgot, signupBox)));
    user.focus();
  }

  // --- Forgot / reset password (public pages) ------------------------------------------
  async function postPublic(url, body) {
    const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await res.json().catch(() => ({}));
    if (res.status === 429) throw new Error("Bạn đã yêu cầu quá nhiều lần. Vui lòng thử lại sau.");
    if (!res.ok) throw new Error(apiMessage(data) || "Lỗi " + res.status);
    return data;
  }
  const backToLogin = () => h("a", { class: "small", href: "#/", text: "← Quay lại đăng nhập" });

  function viewForgotPassword() {
    current = null;
    const email = h("input", { id: "fp_email", type: "email", autocomplete: "email", required: true, placeholder: "ten@congty.vn" });
    const btn = h("button", { class: "btn primary block", type: "submit", text: "Gửi liên kết đặt lại" });
    const msg = h("div", { class: "banner small hidden" });
    const form = h("form", { class: "stack" }, field("Email tài khoản", email), msg, btn);
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); btn.disabled = true; msg.classList.add("hidden");
      try {
        const data = await postPublic("/api/auth/password-reset/", { email: email.value.trim() });
        msg.className = "banner info small"; msg.textContent = data.detail;
        form.replaceChildren(msg);
      } catch (e) {
        msg.className = "banner danger small"; msg.textContent = e.message; btn.disabled = false;
      }
    });
    mount(h("div", { class: "login" }, h("div", { class: "card stack" },
      h("h1", { text: "Quên mật khẩu" }),
      h("p", { class: "muted", text: "Nhập email của tài khoản. Chúng tôi sẽ gửi liên kết để đặt mật khẩu mới (hiệu lực 30 phút)." }),
      form, backToLogin())));
    email.focus();
  }

  function viewResetPassword(uid, token) {
    current = null;
    const pass = h("input", { id: "rp_password", type: "password", autocomplete: "new-password", required: true, minlength: "8" });
    const pass2 = h("input", { id: "rp_password2", type: "password", autocomplete: "new-password", required: true, minlength: "8" });
    const btn = h("button", { class: "btn primary block", type: "submit", text: "Đặt mật khẩu mới" });
    const msg = h("div", { class: "banner danger small hidden" });
    const form = h("form", { class: "stack" }, field("Mật khẩu mới (tối thiểu 8 ký tự)", pass), field("Nhập lại mật khẩu mới", pass2), msg, btn);
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); msg.classList.add("hidden");
      if (pass.value !== pass2.value) { msg.textContent = "Hai mật khẩu không khớp."; msg.classList.remove("hidden"); return; }
      btn.disabled = true;
      try {
        const data = await postPublic("/api/auth/password-reset/confirm/", { uid, token, new_password: pass.value });
        state.refresh = null; state.access = null; state.me = null; store.set("zai.refresh", null);
        form.replaceChildren(h("div", { class: "banner info small", text: data.detail }), h("a", { class: "btn primary block", href: "#/", text: "Đăng nhập" }));
      } catch (e) {
        msg.textContent = e.message; msg.classList.remove("hidden"); btn.disabled = false;
      }
    });
    mount(h("div", { class: "login" }, h("div", { class: "card stack" },
      h("h1", { text: "Đặt lại mật khẩu" }),
      h("p", { class: "muted", text: "Sau khi đổi, mọi phiên đăng nhập cũ của tài khoản sẽ bị đăng xuất." }),
      form, backToLogin())));
    pass.focus();
  }

  // --- Signup + pricing (public pages) -------------------------------------------------
  // The price list comes from /api/auth/plans/ (also says whether public signup is open).
  let plansCache = null;
  async function loadPlans() {
    if (!plansCache) plansCache = fetch("/api/auth/plans/").then((r) => r.ok ? r.json() : Promise.reject(r)).catch((e) => { plansCache = null; throw e; });
    return plansCache;
  }
  const limitLines = (l) => [
    l.max_channels + " kênh Zalo",
    l.max_users + " người dùng (nhân viên)",
    Number(l.max_contacts).toLocaleString("vi-VN") + " liên hệ",
  ];
  function planCard(plan, opts) {
    const o = opts || {};
    const head = h("div", { class: "row spread" }, h("h2", { text: plan.name }), o.badge ? chip(o.badge, o.badgeKind || "info") : null);
    const price = h("div", { class: "plan-price" }, h("strong", { text: plan.price_vnd ? fmtVnd(plan.price_vnd) : "0đ" }), h("span", { class: "muted small", text: plan.price_vnd ? " /tháng" : " miễn phí" }));
    const items = h("ul", { class: "plan-features" }, [...limitLines(plan.limits), ...plan.features].map((t) => h("li", { text: t })));
    return h("div", { class: "card plan" + (o.selected ? " selected" : "") + (plan.code === "pro" ? " featured" : ""), "data-plan": plan.code, onclick: o.onclick || null },
      head, price, h("p", { class: "muted small", text: plan.tagline }),
      h("p", { class: "small plan-summary", text: limitLines(plan.limits).join(" · ") }), items, o.action || null);
  }
  const paymentNote = (online) => h("p", { class: "muted small", text: online
    ? "Mọi tài khoản bắt đầu với gói Base miễn phí. Nâng cấp Pro / Enterprise và thanh toán trực tuyến qua cổng OnePay: thẻ ATM / tài khoản ngân hàng nội địa, thẻ VISA / Mastercard / JCB, Apple Pay, Google Pay, Samsung Pay hoặc quét mã QR. Gói mới có hiệu lực ngay khi thanh toán thành công."
    : "Mọi tài khoản bắt đầu với gói Base miễn phí. Gói Pro và Enterprise được kích hoạt sau khi chúng tôi liên hệ và xác nhận thanh toán." });
  const fmtVnd = (n) => Number(n || 0).toLocaleString("vi-VN") + "đ";

  async function viewPricing() {
    current = null;
    let cfg;
    try { cfg = await loadPlans(); } catch (e) { mount(h("div", { class: "login" }, h("div", { class: "card stack" }, h("h1", { text: "Bảng giá" }), h("p", { class: "muted", text: "Không tải được bảng giá. Vui lòng thử lại." }), backToLogin()))); return; }
    const myTier = state.tenant ? state.tenant.subscription_tier : null;
    const rank = { basic: 0, pro: 1, enterprise: 2 };
    const cards = cfg.plans.map((p) => planCard(p, {
      badge: p.code === "pro" ? "Phổ biến" : myTier === p.code ? "Gói hiện tại" : null,
      action: state.me
        ? (p.code !== "basic" && rank[p.code] >= (rank[myTier] || 0) && can("owner") ? h("a", { class: "btn block primary", href: "#/checkout/" + p.code, text: myTier === p.code ? "Gia hạn" : "Nâng cấp ngay" }) : null)
        : cfg.signup_enabled
        ? h("a", { class: "btn block" + (p.code === "basic" ? " primary" : ""), href: "#/register?plan=" + p.code, text: p.code === "basic" ? "Dùng miễn phí" : "Đăng ký " + p.name })
        : null,
    }));
    mount(h("div", { class: "login wide" }, h("div", { class: "stack signup" },
      h("div", { class: "center stack" }, h("h1", { text: "Chọn gói phù hợp" }), h("p", { class: "muted", text: "Trợ lý AI trả lời tin nhắn Zalo thay bạn. Bắt đầu miễn phí, nâng cấp khi cần." })),
      h("div", { class: "plan-grid" }, cards),
      paymentNote(cfg.online_payment),
      cfg.signup_enabled || state.me ? null : h("div", { class: "banner warn small", text: "Hiện chưa mở đăng ký trực tuyến. Vui lòng liên hệ chúng tôi để được tạo tài khoản." }),
      h("div", { class: "center" }, state.me ? h("a", { class: "small", href: "#/settings/account", text: "← Về trang Tài khoản" }) : backToLogin()))));
  }

  async function viewRegister(planCode) {
    current = null;
    let cfg;
    try { cfg = await loadPlans(); } catch (e) { cfg = null; }
    if (!cfg || !cfg.signup_enabled) {
      mount(h("div", { class: "login" }, h("div", { class: "card stack" }, h("h1", { text: "Đăng ký" }),
        h("p", { class: "muted", text: "Hiện chưa mở đăng ký trực tuyến. Vui lòng liên hệ chúng tôi để được tạo tài khoản." }), backToLogin())));
      return;
    }
    let chosen = cfg.plans.some((p) => p.code === planCode) ? planCode : "basic";
    const picker = h("div", { class: "plan-grid compact" });
    const drawPicker = () => picker.replaceChildren(...cfg.plans.map((p) => planCard(p, {
      selected: p.code === chosen,
      badge: p.code === chosen ? "Đã chọn" : null, badgeKind: "ok",
      onclick: () => { chosen = p.code; drawPicker(); planHint.textContent = hintFor(chosen); },
    })));
    const hintFor = (code) => code === "basic"
      ? "Bạn dùng gói Base miễn phí ngay sau khi kích hoạt email."
      : cfg.online_payment
        ? "Bạn bắt đầu với gói Base miễn phí. Sau khi kích hoạt email, vào Cài đặt › Tài khoản › Nâng cấp gói để thanh toán trực tuyến gói " + cfg.plans.find((p) => p.code === code).name + "."
        : "Bạn bắt đầu với gói Base miễn phí. Chúng tôi sẽ liên hệ để kích hoạt gói " + cfg.plans.find((p) => p.code === code).name + " sau khi xác nhận thanh toán.";
    const planHint = h("div", { class: "banner info small", text: hintFor(chosen) });
    drawPicker();

    const fullName = h("input", { id: "su_name", autocomplete: "name", required: true, maxlength: "150", placeholder: "Nguyễn Văn A" });
    const email = h("input", { id: "su_email", type: "email", autocomplete: "email", required: true, placeholder: "ten@congty.vn" });
    const phone = h("input", { id: "su_phone", type: "tel", autocomplete: "tel", placeholder: "0901 234 567 (không bắt buộc)" });
    const company = h("input", { id: "su_company", autocomplete: "organization", required: true, maxlength: "255", placeholder: "VD: Cửa hàng Hoa Mai" });
    const user = h("input", { id: "su_username", autocomplete: "username", required: true, maxlength: "150", pattern: "[A-Za-z0-9_.@+\\-]+", placeholder: "Không dấu, không dấu cách" });
    const pass = h("input", { id: "su_password", type: "password", autocomplete: "new-password", required: true, minlength: "8" });
    const pass2 = h("input", { id: "su_password2", type: "password", autocomplete: "new-password", required: true, minlength: "8" });
    const terms = h("input", { id: "su_terms", type: "checkbox", required: true });
    const err = h("div", { class: "banner danger small hidden" });
    const btn = h("button", { class: "btn primary block", type: "submit", text: "Tạo tài khoản" });
    const form = h("form", { class: "stack", novalidate: false },
      h("h2", { text: "2. Thông tin của bạn" }),
      field("Họ và tên", fullName), field("Email (để kích hoạt tài khoản)", email), field("Số điện thoại", phone),
      field("Tên doanh nghiệp / cửa hàng", company), field("Tên đăng nhập", user),
      field("Mật khẩu (tối thiểu 8 ký tự)", pass), field("Nhập lại mật khẩu", pass2),
      h("label", { class: "check" }, terms, h("span", { text: "Tôi đồng ý với điều khoản sử dụng và cho phép lưu thông tin để quản lý tài khoản." })),
      err, btn);
    form.addEventListener("input", () => { state.dirty = true; });
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); err.classList.add("hidden");
      if (pass.value !== pass2.value) { err.textContent = "Hai mật khẩu không khớp."; err.classList.remove("hidden"); return; }
      btn.disabled = true;
      try {
        const data = await postPublic("/api/auth/register/", {
          full_name: fullName.value.trim(), email: email.value.trim(), phone: phone.value.trim(),
          tenant_name: company.value.trim(), username: user.value.trim(), password: pass.value,
          plan: chosen, accept_terms: terms.checked,
        });
        if (!data.verification_required) {
          state.access = data.access; state.refresh = data.refresh; store.set("zai.refresh", data.refresh);
          location.hash = "#/"; await boot(); return;
        }
        viewCheckEmail(data.email, data.detail);
      } catch (e) {
        err.textContent = e.message; err.classList.remove("hidden"); btn.disabled = false;
      }
    });
    mount(h("div", { class: "login wide" }, h("div", { class: "stack signup" },
      h("div", { class: "center stack" }, h("h1", { text: "Đăng ký Trợ lý Zalo AI" }), h("p", { class: "muted", text: "Tạo tài khoản trong 1 phút. Không cần thẻ thanh toán." })),
      h("div", { class: "card stack" }, h("h2", { text: "1. Chọn gói" }), picker, planHint),
      h("div", { class: "card" }, form),
      h("div", { class: "center small" }, h("span", { class: "muted", text: "Đã có tài khoản? " }), h("a", { href: "#/", text: "Đăng nhập" })))));
    fullName.focus();
  }

  function resendBox(prefill) {
    const email = h("input", { id: "rs_email", type: "email", autocomplete: "email", required: true, value: prefill || "", placeholder: "ten@congty.vn" });
    const btn = h("button", { class: "btn block", type: "submit", text: "Gửi lại email kích hoạt" });
    const msg = h("div", { class: "banner small hidden" });
    const form = h("form", { class: "stack" }, prefill ? null : field("Email đã đăng ký", email), msg, btn);
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); btn.disabled = true;
      try {
        const data = await postPublic("/api/auth/register/resend/", { email: email.value.trim() });
        msg.className = "banner info small"; msg.textContent = data.detail;
      } catch (e) { msg.className = "banner danger small"; msg.textContent = e.message; }
      setTimeout(() => { btn.disabled = false; }, 30000);
    });
    return form;
  }

  function viewCheckEmail(email, detail) {
    current = null;
    mount(h("div", { class: "login" }, h("div", { class: "card stack" },
      h("h1", { text: "Kiểm tra email của bạn" }),
      h("p", { text: detail || ("Chúng tôi đã gửi liên kết kích hoạt tới " + email + ".") }),
      h("p", { class: "muted small", text: "Không thấy email? Hãy xem thư mục Spam / Quảng cáo, hoặc gửi lại." }),
      resendBox(email), backToLogin())));
  }

  async function viewVerifyEmail(token) {
    current = null;
    mount(h("div", { class: "login" }, h("div", { class: "card stack" }, h("h1", { text: "Đang kích hoạt tài khoản…" }))));
    let res, data;
    try {
      res = await fetch("/api/auth/register/verify/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }) });
      data = await res.json().catch(() => ({}));
    } catch (e) { res = { ok: false, status: 0 }; data = { detail: "Không kết nối được máy chủ." }; }
    if (res.ok) {
      state.access = data.access; state.refresh = data.refresh; store.set("zai.refresh", data.refresh);
      location.hash = "#/"; await boot(); toast("Đã kích hoạt tài khoản. Chào mừng bạn!"); return;
    }
    const already = res.status === 409;
    mount(h("div", { class: "login" }, h("div", { class: "card stack" },
      h("h1", { text: already ? "Tài khoản đã kích hoạt" : "Không kích hoạt được" }),
      h("p", { class: "muted", text: apiMessage(data) || "Liên kết không hợp lệ." }),
      already ? h("a", { class: "btn primary block", href: "#/", text: "Đăng nhập" })
        : data && data.code === "deleted" ? h("a", { class: "btn primary block", href: "#/register", text: "Đăng ký lại" }) : resendBox(""),
      already ? null : backToLogin())));
  }

  // --- Router + boot -----------------------------------------------------------------
  const ROUTES = [
    [/^#\/?$/, viewDashboard],
    [/^#\/approvals$/, viewApprovals],
    [/^#\/conversations$/, viewConversations],
    [/^#\/conversations\/(\d+)$/, viewConversation],
    [/^#\/owner-sends$/, viewOwnerSends],
    [/^#\/contacts$/, viewContacts],
    [/^#\/contacts\/(\d+)$/, viewContact],
    [/^#\/channels(?:\?.*)?$/, viewChannels],
    [/^#\/channels\/connect$/, () => viewChannelConnect(null)],
    [/^#\/channels\/(\d+)\/connect$/, viewChannelConnect],
    [/^#\/groups$/, viewGroups],
    [/^#\/analytics$/, viewAnalytics],
    [/^#\/more$/, viewMore],
    [/^#\/settings$/, viewSettings],
    [/^#\/settings\/ai$/, viewSettingsAI],
    [/^#\/settings\/rules$/, viewSettingsRules],
    [/^#\/settings\/aiva$/, viewSettingsAIVA],
    [/^#\/settings\/account$/, viewSettingsAccount],
    [/^#\/settings\/staff$/, viewSettingsStaff],
    [/^#\/settings\/audit$/, viewSettingsAudit],
    [/^#\/settings\/kpi(?:\?week=(\d{4}-\d{2}-\d{2}))?$/, viewSettingsKPI],
    [/^#\/operator$/, viewOperator],
    [/^#\/invite\/([0-9a-f-]{36})$/, viewAcceptInvite],
    [/^#\/forgot-password$/, viewForgotPassword],
    [/^#\/reset-password\/([A-Za-z0-9_-]{1,64})\/([A-Za-z0-9-]{1,128})$/, viewResetPassword],
    [/^#\/pricing$/, viewPricing],
    [/^#\/checkout\/(pro|enterprise)$/, viewCheckout],
    [/^#\/billing\/result\/([A-Za-z0-9]{1,40})$/, viewBillingResult],
    [/^#\/verify-email\/([A-Za-z0-9_:-]{10,400})$/, viewVerifyEmail],
  ];
  // Pages that work without being logged in.
  const PUBLIC_ROUTES = [
    [/^#\/pricing$/, viewPricing],
    [/^#\/register(?:\?plan=(\w+))?$/, viewRegister],
    [/^#\/verify-email\/([A-Za-z0-9_:-]{10,400})$/, viewVerifyEmail],
    [/^#\/forgot-password$/, viewForgotPassword],
    [/^#\/reset-password\/([A-Za-z0-9_-]{1,64})\/([A-Za-z0-9-]{1,128})$/, viewResetPassword],
    [/^#\/invite\/([0-9a-f-]{36})$/, viewAcceptInvite],
  ];
  function publicRoute() {
    for (const [re, view] of PUBLIC_ROUTES) {
      const m = (location.hash || "").match(re);
      if (m) { window.scrollTo(0, 0); view(...m.slice(1)); return true; }
    }
    return false;
  }
  function route() {
    if (!state.me) return publicRoute() || viewLogin();
    const hash = location.hash || "#/";
    for (const [re, view] of ROUTES) {
      const m = hash.match(re);
      if (m) { window.scrollTo(0, 0); return view(...m.slice(1)); }
    }
    location.hash = "#/";
  }
  function render() { route(); }

  async function boot() {
    try {
      state.me = await api("/api/auth/me/");
      [state.tenant, state.stats] = await Promise.all([api("/api/tenant/"), api("/api/dashboard/stats/")]);
    } catch (e) {
      state.me = null;
      if (e.status === 401 && publicRoute()) return;
      return viewLogin(e.status === 401 ? "" : "Không kết nối được máy chủ: " + e.message);
    }
    route();
    connectWS();
  }

  window.addEventListener("hashchange", route);
  if (state.refresh) boot(); else route();
})();
