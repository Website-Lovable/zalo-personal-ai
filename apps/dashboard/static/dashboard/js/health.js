/* Trợ lý Zalo AI admin UI — Sức khỏe hệ thống, cảnh báo khẩn, hạn mức gói (V6.0 GĐ4).
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

const LEVEL = {
  ok: { chip: "ok", text: "Bình thường", icon: "●" },
  warn: { chip: "warn", text: "Cần xem", icon: "▲" },
  bad: { chip: "danger", text: "Có sự cố", icon: "■" },
  off: { chip: "", text: "Không dùng", icon: "○" },
};
const levelChip = (lv, text) => chip((LEVEL[lv] || LEVEL.ok).icon + " " + (text || (LEVEL[lv] || LEVEL.ok).text), (LEVEL[lv] || LEVEL.ok).chip);
const ALERT_KIND = { human_needed: "Khách cần người", channel_down: "Kênh ngừng hoạt động", hot_lead: "Khách tiềm năng nóng" };
const ago = (iso) => {
  if (!iso) return "—";
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return "vừa xong";
  if (mins < 60) return mins + " phút trước";
  const hours = Math.round(mins / 60);
  if (hours < 48) return hours + " giờ trước";
  return Math.round(hours / 24) + " ngày trước (" + fmtTime(iso) + ")";
};

// --- Browser notifications for urgent alerts ------------------------------------------
const notifySupported = () => typeof Notification !== "undefined";
function browserNotify(ev) {
  if (!notifySupported() || Notification.permission !== "granted" || store.get("zai.notify") === "off") return;
  try {
    const n = new Notification(ev.title || PRODUCT_NAME, { body: ev.body || "", tag: "zai-alert-" + ev.id, icon: "/static/dashboard/icons/zalova-192.png" });
    n.onclick = () => { window.focus(); if (ev.href) location.hash = ev.href; n.close(); };
  } catch (e) { /* some phones only allow notifications from a service worker */ }
}
function notifyToggle() {
  if (!notifySupported()) return h("p", { class: "muted small", text: "Trình duyệt này không hỗ trợ thông báo. Cảnh báo vẫn hiện trong trang và gửi qua Zalo." });
  const state_ = () => Notification.permission === "granted" && store.get("zai.notify") !== "off" ? "on" : Notification.permission === "denied" ? "denied" : "off";
  const box = h("div", { class: "row spread" });
  const draw = () => {
    const st = state_();
    const btn = h("button", { class: "btn small" + (st === "on" ? "" : " primary"), id: "notify-toggle", text: st === "on" ? "Tắt thông báo trên máy này" : "Bật thông báo trên máy này" });
    btn.addEventListener("click", async () => {
      if (st === "on") { store.set("zai.notify", "off"); return draw(); }
      store.set("zai.notify", null);
      const res = await Notification.requestPermission();
      if (res === "granted") { toast("Đã bật thông báo trên trình duyệt này."); browserNotify({ id: "test", title: "Đã bật thông báo", body: "Cảnh báo khẩn sẽ hiện ở đây cả khi bạn đang mở trang khác." }); }
      draw();
    });
    box.replaceChildren(
      h("div", { class: "grow" }, h("strong", { text: "Thông báo trên trình duyệt" }),
        h("div", { class: "muted small", text: st === "on" ? "Đang bật trên máy này." : st === "denied" ? "Trình duyệt đang chặn thông báo của trang này. Mở biểu tượng ổ khóa cạnh địa chỉ trang để cho phép." : "Đang tắt trên máy này." })),
      st === "denied" ? null : btn);
  };
  draw();
  return box;
}

// --- Plan quota bar --------------------------------------------------------------------
function quotaCard(q, opts = {}) {
  const rows = q.items.filter((i) => i.limit).map((i) => {
    const fill = h("div", { class: "fill" + (i.level === "bad" ? " bad" : i.level === "warn" ? " warn" : "") });
    fill.style.width = Math.max(2, i.pct || 0) + "%";
    return h("div", { class: "bar-row quota-row", "data-key": i.key },
      h("span", { class: "ellipsis", text: i.name }),
      h("div", { class: "track", role: "progressbar", "aria-valuenow": i.pct, "aria-valuemin": 0, "aria-valuemax": 100, "aria-label": i.name }, fill),
      h("span", { class: "num", text: fmtNum(i.used) + "/" + fmtNum(i.limit) }));
  });
  const nudge = q.nudge ? h("div", { class: "banner warn", id: "quota-nudge" },
    h("span", { class: "grow", text: q.nudge_text }),
    can("owner") ? h("a", { class: "btn small primary", href: "#/plan", text: "Nâng cấp gói" }) : h("span", { class: "small", text: "Báo chủ tài khoản để nâng cấp." })) : null;
  if (opts.compact && !q.nudge) return null;
  return h("div", { class: "card stack", id: "quota-card" },
    h("div", { class: "row spread" }, h("h2", { text: "Hạn mức gói " + q.tier_name }), h("a", { class: "small", href: "#/plan", text: "Chi tiết gói" })),
    nudge, h("div", { class: "bars" }, rows));
}

// Compact strip for "Hôm nay": nothing when everything is fine.
async function healthStrip() {
  if (!can("admin")) return null;
  let data;
  try { data = await api("/api/ops/health/"); } catch (e) { return null; }
  // A brand new account has nothing connected yet: the setup card already says what to do.
  if (!data.channels.items.length && !data.failures.failed) return null;
  const bad = data.channels.items.filter((r) => r.level === "bad");
  if (data.level === "ok" || (data.level === "warn" && !bad.length && !data.failures.failed)) return null;
  const parts = [];
  if (bad.length) parts.push(bad.length + " kênh Zalo không hoạt động (" + bad.map((r) => r.name).join(", ") + ")");
  if (data.failures.failed) parts.push(data.failures.failed + " tin lỗi trong 24 giờ");
  if (data.platform_level === "bad") parts.push("dịch vụ chung đang gián đoạn, đội kỹ thuật đang xử lý");
  if (!parts.length) parts.push("có mục cần xem");
  return h("a", { class: "banner " + (data.level === "bad" ? "danger" : "warn"), href: "#/health", id: "health-strip" },
    h("strong", { text: "Sức khỏe hệ thống: " }), h("span", { class: "grow", text: parts.join(" · ") + ". Xem cách khắc phục →" }));
}

// --- Page: Sức khỏe hệ thống -----------------------------------------------------------
async function viewHealth() {
  current = { live: (ev) => { if (ev && /^(channel\.|alert\.)/.test(ev.type)) viewHealth(); } };
  await page("Sức khỏe hệ thống", async () => {
    const [data, quota] = await Promise.all([api("/api/ops/health/"), api("/api/ops/quota/")]);
    const block = (id, title, lv, ...body) => h("section", { class: "card stack health-block", id: "health-" + id, "data-level": lv },
      h("div", { class: "row spread" }, h("h2", { text: title }), levelChip(lv)), ...body);

    const summary = h("div", { class: "banner " + ({ ok: "ok", warn: "warn", bad: "danger" }[data.level] || "info"), id: "health-summary" },
      h("strong", { text: data.level === "ok" ? "Mọi thứ đang chạy bình thường." : data.level === "warn" ? "Có mục cần xem." : "Có sự cố: một số khách có thể không được trả lời." }),
      h("span", { class: "grow small", text: "Kiểm tra lúc " + fmtTime(data.checked_at) }),
      h("button", { class: "btn small", text: "Kiểm tra lại", onclick: () => viewHealth() }));

    const channels = data.channels.items.length
      ? h("div", { class: "list" }, data.channels.items.map((r) => h("div", { class: "list-item health-row", "data-level": r.level, "data-channel": r.id },
          h("div", { class: "row spread" },
            h("strong", { class: "ellipsis", text: r.name }),
            roleChip(r.identity),
            levelChip(r.level, r.level === "ok" ? "Đang chạy" : null)),
          h("div", { class: "muted small", text: label("channel_type", r.channel_type) + (r.identity && r.identity.phone_masked ? " · " + r.identity.phone_masked : "") + " · " + label("channel_status", r.status) + " · " + label("mode", r.mode) +
            " · Tin đến gần nhất: " + ago(r.last_inbound_at) }),
          r.problem ? h("p", { class: "small", text: r.problem + (r.since ? " Từ: " + fmtTime(r.since) + "." : "") }) : null,
          r.fix_href && can("admin") ? h("a", { class: "btn small" + (r.level === "bad" ? " primary" : ""), href: r.fix_href, text: r.fix || "Xem kênh" }) : null)))
      : h("div", { class: "empty card flat" }, h("p", { text: "Chưa có kênh Zalo nào." }), h("a", { class: "btn primary small", href: "#/start", text: "Bắt đầu cài đặt" }));

    const f = data.failures;
    const failures = f.failed || f.retrying
      ? h("div", { class: "stack-tight" },
          h("p", { class: "small", text: f.failed + " tin AI xử lý lỗi" + (f.retrying ? ", " + f.retrying + " tin đang chờ gửi lại" : "") + " trong " + f.hours + " giờ qua." }),
          h("div", { class: "list health-list" }, f.items.map((it) => h("a", { class: "list-item row", href: "#/conversations/" + it.conversation_id },
            h("span", { class: "grow ellipsis", text: it.contact + ": " + it.error }), h("span", { class: "muted small", text: fmtTime(it.at) })))))
      : h("p", { class: "muted small", text: "Không có tin lỗi trong " + f.hours + " giờ qua." });

    const side = data.sidecar;
    const sidecarBody = side.level === "off"
      ? h("p", { class: "muted small", text: "Không dùng Zalo cá nhân trên máy chủ này." })
      : h("p", { class: "small", text: side.reachable ? "Bộ kết nối Zalo cá nhân đang chạy" + (side.sessions !== null ? ", giữ " + side.sessions + " phiên đăng nhập." : ".") + (side.active === false ? " Máy này đang ở chế độ dự phòng." : "")
          : "Không liên lạc được bộ kết nối Zalo cá nhân: mọi kênh Zalo cá nhân đang không nhận tin. Khởi động lại bộ kết nối trên máy chủ." });

    const m = data.machines;
    const machineBody = data.staff
      ? h("div", { class: "stack-tight small" },
          h("p", { text: "Máy đang phục vụ: " + (m.leader || "không có") + (m.cluster ? " (chế độ hai máy)" : "") }),
          h("p", { class: "muted", text: m.standby_note }),
          h("p", { text: "Bộ xử lý nền: " + (m.worker_seconds === null ? "chưa thấy hoạt động" : "báo cách đây " + m.worker_seconds + " giây") }))
      : h("p", { class: "muted small", text: m.level === "ok" ? "Máy chủ đang hoạt động bình thường." : "Máy chủ đang có sự cố, đội kỹ thuật đã được báo." });

    const b = data.backup;
    const backupBody = h("div", { class: "stack-tight small" },
      h("p", { text: b.at ? "Bản sao lưu gần nhất: " + ago(b.at) + "." : "Chưa ghi nhận bản sao lưu nào." }),
      data.staff && b.detail && Object.keys(b.detail).length ? h("p", { class: "muted", text: Object.entries(b.detail).map(([k, v]) => k + ": " + v).join(" · ") }) : null,
      b.note ? h("p", { class: "muted", text: b.note }) : null);

    const serviceBody = h("div", { class: "stack-tight small" },
      h("p", { text: data.platform_level === "bad" ? "Dịch vụ đang gián đoạn. Đội kỹ thuật đang xử lý, bạn không cần làm gì. Tin khách nhắn vẫn nằm trong Zalo của bạn." : "Dịch vụ đang hoạt động bình thường." }),
      b.at ? h("p", { class: "muted", text: "Dữ liệu của bạn được sao lưu gần nhất: " + ago(b.at) + "." }) : null);

    const alerts = data.alerts.length
      ? h("div", { class: "list health-list" }, data.alerts.map((a) => h("a", { class: "list-item row", href: a.href || "#/health" },
          chip(ALERT_KIND[a.kind] || a.kind, a.kind === "channel_down" ? "danger" : a.kind === "hot_lead" ? "warn" : "info"),
          h("span", { class: "grow", text: a.title }),
          h("span", { class: "muted small", text: fmtTime(a.at) + (a.zalo_status === "zalo:ok" ? " · đã báo Zalo" : "") }))))
      : h("p", { class: "muted small", text: "Chưa có cảnh báo khẩn nào." });

    return h("div", { class: "stack" },
      summary,
      block("channels", "Kênh Zalo", data.channels.level, channels),
      block("failures", "Tin lỗi 24 giờ qua", f.level, failures),
      // Servers, connector and backups are run by the platform. A customer only needs to know
      // whether the service is up and that there is nothing for them to repair.
      data.staff ? h("div", { class: "grid-2" },
        block("sidecar", "Bộ kết nối Zalo cá nhân", side.level, sidecarBody),
        block("machines", "Máy chủ", m.level, machineBody)) : block("service", "Dịch vụ chung", data.platform_level, serviceBody),
      data.staff ? block("backup", "Sao lưu dữ liệu", b.level, backupBody) : null,
      quotaCard(quota),
      h("section", { class: "card stack", id: "health-alerts" },
        h("div", { class: "row spread" }, h("h2", { text: "Cảnh báo khẩn gần đây" }), can("admin") ? h("a", { class: "small", href: "#/settings/alerts", text: "Cài đặt cảnh báo" }) : null),
        alerts),
      h("p", { class: "muted small" }, "Không hiểu một từ? ", h("a", { href: "#/help/terms", text: "Xem giải thích thuật ngữ" }), "."));
  });
}

// --- Page: Cài đặt › Cảnh báo khẩn ---------------------------------------------------
// Lịch sử cảnh báo: cùng dữ liệu với khối trên trang Sức khỏe, nhưng đầy đủ, lọc được
// theo loại và có nút "Tải thêm" (API /api/ops/alerts/ đã có sẵn, trước đây UI chưa dùng).
let alertKindFilter = "";
const ALERT_ZALO = {
  "zalo:ok": "Đã nhắn Zalo cho bạn",
  "zalo:off": "Chưa nhắn Zalo: đang tắt gửi qua Zalo",
  "zalo:not_configured": "Chưa nhắn Zalo: chưa chọn tài khoản gửi",
  "zalo:channel_not_active": "Chưa nhắn Zalo: kênh gửi không hoạt động",
  "zalo:daily_cap": "Chưa nhắn Zalo: đã chạm hạn mức tin mỗi ngày",
};
const alertZaloText = (status) => {
  if (!status) return "Chỉ hiện trong ứng dụng";
  return ALERT_ZALO[status] || "Chưa nhắn được qua Zalo";
};
function alertHistoryRow(a) {
  return h("article", { class: "card stack-tight alert-card", "data-kind": a.kind },
    h("div", { class: "row spread" },
      chip(ALERT_KIND[a.kind] || a.kind, a.kind === "channel_down" ? "danger" : a.kind === "hot_lead" ? "warn" : "info"),
      h("span", { class: "muted small", text: fmtTime(a.at) })),
    h("strong", { text: a.title }),
    a.body ? h("p", { class: "small", text: a.body }) : null,
    h("div", { class: "row small" },
      h("span", { class: "muted grow", text: alertZaloText(a.zalo_status) }),
      a.href ? h("a", { class: "btn small", href: a.href, text: "Mở việc này" }) : null));
}

async function viewSettingsAlerts() {
  current = null;
  await page("Cảnh báo khẩn", async () => {
    const [cfg, channels] = await Promise.all([api("/api/ops/alerts/settings/"), api("/api/channels/?page_size=100").catch(() => ({ results: [] }))]);
    const ro = !can("owner");
    const box = (id, text, checked, note) => h("label", { class: "row check-row" },
      h("input", { type: "checkbox", id, checked: checked ? true : null, disabled: ro ? true : null }),
      h("span", { class: "grow" }, h("span", { text }), note ? h("span", { class: "muted small block-note", text: note }) : null));
    const kindBoxes = [
      box("on_human_needed", "Khách cần người xử lý", cfg.on_human_needed, "Khách đòi gặp người, khách bực, hoặc AI không chắc nên dừng lại."),
      box("on_channel_down", "Kênh Zalo ngừng hoạt động", cfg.on_channel_down, "Mất kết nối hoặc bị Zalo hạn chế — khách nhắn vào sẽ không ai trả lời."),
      box("on_hot_lead", "Khách tiềm năng nóng", cfg.on_hot_lead, "Khách nhắn muốn mua, muốn đặt, hoặc hỏi gấp."),
    ];
    const list = (channels.results || []).filter((c) => c.status === "active");
    const sender = select("notify_channel", Object.fromEntries([["", "— Theo cài đặt báo khách tiềm năng —"], ...list.map((c) => [String(c.id), c.name + " (" + label("channel_type", c.channel_type) + ")"])]), cfg.notify_channel ? String(cfg.notify_channel) : "", { disabled: ro ? true : null });
    const zaloId = h("input", { id: "notify_zalo_user_id", value: cfg.notify_zalo_user_id || "", placeholder: "Ví dụ: 1234567890123456789", disabled: ro ? true : null });
    // Mã Zalo không hiện ở đâu trong ứng dụng, nên cho chọn người nhận theo tên thay vì bắt gõ.
    const found = h("div", { class: "row", id: "zalo-id-results" });
    const finder = h("div", { class: "stack-tight" },
      h("input", { type: "search", id: "zalo-id-search", placeholder: "Hoặc tìm người nhận theo tên…", "aria-label": "Tìm người nhận cảnh báo theo tên" }), found);
    finder.querySelector("input").addEventListener("input", debounce(async (ev) => {
      const q = ev.target.value.trim();
      if (!q) return found.replaceChildren();
      if (!sender.value) return found.replaceChildren(h("span", { class: "muted small", text: "Chọn “Tài khoản gửi” trước đã." }));
      try {
        const res = await api("/api/contacts/?page_size=5&channel=" + sender.value + "&search=" + encodeURIComponent(q));
        if (ev.target.value.trim() !== q) return; // đã gõ tiếp
        found.replaceChildren(...(res.results.length
          ? res.results.map((c) => h("button", { class: "btn small", text: c.display_name || c.zalo_user_id, onclick: () => { zaloId.value = c.zalo_user_id; found.replaceChildren(h("span", { class: "small", text: "Đã chọn " + (c.display_name || c.zalo_user_id) + ". Bấm Lưu cài đặt để áp dụng." })); } }))
          : [h("span", { class: "muted small", text: "Không thấy ai tên “" + q + "” trên tài khoản gửi này." })]));
      } catch (e) { found.replaceChildren(errorBox(e)); }
    }, 300));
    const zaloOn = box("zalo_enabled", "Gửi cảnh báo qua Zalo", cfg.zalo_enabled, "Tắt thì cảnh báo vẫn được ghi lại và vẫn hiện trên trình duyệt, chỉ không nhắn Zalo.");
    const cap = h("input", { id: "daily_zalo_cap", type: "number", min: "1", max: "100", value: cfg.daily_zalo_cap, disabled: ro ? true : null });
    const target = cfg.target.configured
      ? h("div", { class: "banner ok", text: "Cảnh báo Zalo sẽ gửi từ kênh “" + cfg.target.channel_name + "”" + (cfg.target.from_crs ? " (đang dùng cài đặt báo khách tiềm năng)." : ".") })
      : h("div", { class: "banner warn", text: "Chưa chọn tài khoản gửi cảnh báo Zalo. Cảnh báo vẫn hiện trong trang và trên trình duyệt." });
    const save = h("button", { class: "btn primary", text: "Lưu cài đặt", disabled: ro ? true : null });
    save.addEventListener("click", async () => {
      const body = { notify_channel: sender.value ? Number(sender.value) : null, notify_zalo_user_id: zaloId.value.trim(), daily_zalo_cap: Number(cap.value) };
      for (const id of ["zalo_enabled", "on_human_needed", "on_channel_down", "on_hot_lead"]) body[id] = document.getElementById(id).checked;
      if (!body.on_human_needed && !body.on_channel_down && !body.on_hot_lead
        && !await askConfirm("Tắt hết cả ba loại cảnh báo?\n\nSẽ không còn tin nào báo cho bạn khi kênh Zalo chết hoặc khách cần người xử lý.", { okText: "Tắt hết", danger: true })) return;
      try { await api("/api/ops/alerts/settings/", { method: "PATCH", body }); toast("Đã lưu cài đặt cảnh báo."); viewSettingsAlerts(); }
      catch (e) { toast(e.message, "error"); }
    });
    // Gửi thử là tin thật đi ra Zalo, nên hỏi lại một lần trước khi gửi.
    const test = h("button", { class: "btn", text: "Gửi thử một cảnh báo", disabled: ro ? true : null });
    test.addEventListener("click", async () => {
      if (!await askConfirm("Gửi một cảnh báo thử ngay bây giờ?\n\n" + (cfg.target.configured && cfg.zalo_enabled
        ? "Một tin Zalo thật sẽ được gửi từ kênh “" + cfg.target.channel_name + "” và tính vào hạn mức mỗi ngày."
        : "Chưa gửi được qua Zalo với cài đặt đang lưu, nên cảnh báo thử chỉ hiện trong ứng dụng.") + " Thay đổi chưa bấm Lưu sẽ không được áp dụng.", { okText: "Gửi thử", danger: false })) return;
      test.disabled = true;
      try { const r = await api("/api/ops/alerts/test/", { method: "POST" }); toast(r.detail); viewSettingsAlerts(); }
      catch (e) { toast(e.message, "error"); test.disabled = false; }
    });

    const kindTabs = h("div", { class: "tabs", id: "alert-kind-tabs", role: "group", "aria-label": "Lọc cảnh báo theo loại" },
      Object.entries({ "": "Tất cả", ...ALERT_KIND }).map(([key, name]) =>
        h("button", { class: "btn small", "aria-pressed": key === alertKindFilter ? "true" : "false", "data-kind": key, text: name, onclick: () => { alertKindFilter = key; viewSettingsAlerts(); } })));
    const history = h("div", { class: "stack", id: "alert-history" });
    try {
      const data = await api("/api/ops/alerts/" + (alertKindFilter ? "?kind=" + alertKindFilter : ""));
      const rows = h("div", { class: "list" }, data.results.map(alertHistoryRow));
      history.replaceChildren(
        data.results.length ? rows : empty(alertKindFilter ? "Chưa có cảnh báo loại này." : "Chưa có cảnh báo khẩn nào — hệ thống chưa gặp sự cố nào đáng báo."),
        moreButton(rows, data.next, alertHistoryRow) || "");
    } catch (e) { history.replaceChildren(errorBox(e)); }

    return h("div", { class: "stack" },
      h("div", { class: "card stack" },
        h("h2", { text: "Cảnh báo khẩn là gì" }),
        h("p", { class: "muted small", text: "Khi có việc mà trợ lý AI không tự xử lý được, hệ thống báo bạn ngay theo ba đường: hiện trong trang Sức khỏe hệ thống, bật thông báo trên trình duyệt, và nhắn Zalo cho bạn. Mỗi khách chỉ báo một lần cho cùng một việc; kênh Zalo còn ngừng thì mỗi ngày nhắc lại một lần." })),
      h("div", { class: "card stack" }, h("h2", { text: "Báo cho tôi khi" }), ...kindBoxes),
      h("div", { class: "card stack" }, h("h2", { text: "Trên trình duyệt" }), notifyToggle()),
      h("div", { class: "card stack" }, h("h2", { text: "Qua Zalo" }),
        h("p", { class: "muted small", text: "Zalo không cho một tài khoản tự nhắn cho chính nó, nên cảnh báo được gửi từ một tài khoản Zalo khác của bạn đã kết nối ở đây (ví dụ tài khoản trợ lý) tới tài khoản chính của bạn." }),
        target, zaloOn, field("Tài khoản gửi", sender), field("Mã Zalo nhận cảnh báo", zaloId), ro ? null : finder,
        h("p", { class: "muted small", text: "Mã Zalo là dãy số định danh người nhận, mỗi tài khoản gửi nhìn thấy một mã khác nhau. Không cần gõ tay: dùng tài khoản nhận nhắn cho tài khoản gửi một tin, rồi tìm tên ở ô trên và bấm chọn." }),
        field("Tối đa tin Zalo mỗi ngày", cap),
        h("p", { class: "muted small", text: "Tính trong 24 giờ gần nhất. Quá số này hệ thống ngừng nhắn Zalo để không làm phiền; cảnh báo vẫn được ghi lại ở mục dưới." })),
      ro ? h("p", { class: "muted small", text: "Chỉ chủ tài khoản được đổi cài đặt này." }) : h("div", { class: "row" }, save, test),
      h("div", { class: "card stack" },
        h("div", { class: "row spread" }, h("h2", { text: "Lịch sử cảnh báo" }), h("a", { class: "small", href: "#/health", text: "Xem sức khỏe hệ thống" })),
        kindTabs, history));
  });
}
