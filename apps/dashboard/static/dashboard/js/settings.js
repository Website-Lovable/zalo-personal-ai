/* Trợ lý Zalo AI admin UI — Cài đặt: menu, Quy tắc trả lời, Tích hợp AIVA (Trợ lý AI: ai-settings.js).
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

// More (mobile) --------------------------------------------------------------------
function viewMore() {
  current = null;
  const items = navItems().filter((item) => item.desktop);
  // One line per item, same shape as Cài đặt: the icon is boxed so it can never grow.
  mount(shell("Thêm", h("div", { class: "list" }, ...items.map((item) => h("a", { class: "card list-item row settings-row", href: item.href },
    h("span", { class: "settings-icon" }, icon(item.icon)), h("span", { class: "grow", text: item.name }),
    item.badge && state.stats && state.stats[item.badge] ? h("span", { class: "badge", text: state.stats[item.badge] }) : null,
    h("span", { class: "muted", text: "›" }))),
  // On a phone the top bar has no room for it, or the page title is cut to a few letters.
  state.imp ? null : h("button", { class: "btn block", id: "more-logout", onclick: logout, text: "Đăng xuất" }))));
}

// Settings --------------------------------------------------------------------------
function settingsGroup(title, items) {
  if (!items.length) return null;
  return h("div", { class: "settings-group" },
    h("h3", { class: "settings-group-title", text: title }),
    h("div", { class: "list" }, items.map(([href, t, d, ic]) => h("a", { class: "card list-item row settings-row", href },
      ic ? h("span", { class: "settings-icon" }, icon(ic)) : null,
      h("div", { class: "grow" }, h("strong", { text: t }), h("div", { class: "muted small", text: d })),
      h("span", { class: "muted", text: "›" })))));
}
function viewSettings() {
  current = null;
  const aiGroup = [
    ["#/settings/ai", "Trợ lý AI", "Hồ sơ, giọng nói, kiến thức riêng, kỹ năng AI", "brain"],
    ["#/knowledge", "Kho tri thức của bạn", "Nối Google Drive, Notion, blog của bạn hoặc tải file lên", "image"],
    ["#/settings/rules", "Quy tắc trả lời", "Khi nào AI tự trả lời, khi nào cần duyệt", "check"],
  ];
  const bizGroup = [
    ["#/settings/account", "Tài khoản & người dùng", "Thông tin của bạn, đổi mật khẩu, tổ chức và người dùng", "people"],
    ["#/plan", "Gói và thanh toán", "Gói hiện tại, so sánh gói, nâng cấp", "wallet"],
    state.affiliateOn ? ["#/affiliate", "Giới thiệu bạn bè", "Mã giới thiệu, hoa hồng, hồ sơ nhận tiền", "people"] : null,
    can("owner") ? ["#/settings/kpi", "KPI và hiệu quả", "Đo hiệu quả trợ lý AI theo tuần", "chart"] : null,
    // Đợt C: mô tả đúng việc trang này làm được. Giao kênh cho từng nhân viên chưa có trong
    // ứng dụng (dữ liệu có, nhưng chưa khóa quyền theo kênh), nên không hứa ở đây.
    can("admin") ? ["#/settings/staff", "Nhân viên", "Mời nhân viên, đổi vai, khóa đăng nhập hoặc xóa tài khoản", "people"] : null,
  ].filter(Boolean);
  const techGroup = [
    can("admin") ? ["#/settings/leads", "Chuyển khách mới (email, CRS, API)", "Nhận báo khách để lại số, nối phần mềm quản lý khách và công cụ AI của bạn", "send"] : null,
    // Đợt A: AIVA is the platform's own back office, not something a renting customer sets up.
    isPlatformStaff() ? ["#/settings/aiva", "Tích hợp AIVA (chỉ quản trị nền tảng)", "Chế độ, hàng đợi sự kiện, nhật ký trao đổi", "channel"] : null,
    can("admin") ? ["#/settings/alerts", "Cảnh báo khẩn", "Báo qua Zalo và trình duyệt khi có sự cố", "pulse"] : null,
    can("admin") ? ["#/settings/audit", "Nhật ký hệ thống", "Lịch sử thao tác của tất cả người dùng", "gear"] : null,
  ].filter(Boolean);
  const helpGroup = [
    can("admin") ? ["#/start", "Cài đặt 5 bước", "Chọn mẫu ngành, giới thiệu trợ lý, kết nối Zalo", "home"] : null,
    ["#/help/terms", "Giải thích thuật ngữ", "Các từ trong ứng dụng, giải thích bằng lời thường", "help"],
  ].filter(Boolean);
  mount(shell("Cài đặt", h("div", { class: "stack" },
    settingsGroup("Trợ lý AI", aiGroup),
    settingsGroup("Tài khoản & thanh toán", bizGroup),
    settingsGroup("Kỹ thuật & tích hợp", techGroup),
    settingsGroup("Trợ giúp", helpGroup))));
}

// --- Quy tắc trả lời -------------------------------------------------------------
// One dialog for editing a rule. Returns the changed fields, or null when cancelled.
function ruleDialog(rule, groupName, topPriority) {
  return openDialog((close) => {
    const name = h("input", { id: "rule_edit_name", value: rule.name || "" });
    const action = select("rule_edit_action", L.rule_action, rule.action);
    const group = select("rule_edit_group", { "": "— Mọi liên hệ —", ...groupName }, rule.contact_group ? String(rule.contact_group) : "");
    const keywords = h("input", { id: "rule_edit_keywords", value: (rule.keyword_triggers || []).join(", "), placeholder: "giá, báo giá, hợp đồng" });
    const priority = h("input", { id: "rule_edit_priority", type: "number", value: String(rule.priority) });
    const from = h("input", { id: "rule_edit_from", type: "time", value: (rule.time_range_start || "").slice(0, 5) });
    const to = h("input", { id: "rule_edit_to", type: "time", value: (rule.time_range_end || "").slice(0, 5) });
    const ok = h("button", { type: "submit", class: "btn primary", text: "Lưu quy tắc" });
    const cancel = h("button", { type: "button", class: "btn ghost", text: "Hủy", onclick: () => close(null) });
    const form = h("form", { class: "stack" },
      h("p", { class: "dialog-title", text: "Sửa quy tắc" }),
      field("Tên", name), field("Hành động", action), field("Áp dụng cho nhóm", group),
      field("Từ khóa kích hoạt (phân cách bằng dấu phẩy)", keywords),
      field("Độ ưu tiên (số càng cao càng được xét trước)", priority),
      h("p", { class: "muted small", text: "Quy tắc đang được xét trước hết có ưu tiên " + topPriority + "." }),
      h("div", { class: "row" }, h("div", { class: "grow" }, field("Chỉ áp dụng từ giờ", from)), h("div", { class: "grow" }, field("đến giờ", to))),
      h("p", { class: "muted small", text: "Để trống cả hai ô giờ thì quy tắc áp dụng cả ngày." }),
      h("div", { class: "row dialog-actions" }, cancel, ok));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (!name.value.trim()) return toast("Cần đặt tên quy tắc.", "error");
      if (!from.value !== !to.value) return toast("Cần cả giờ bắt đầu và giờ kết thúc.", "error");
      close({
        name: name.value.trim(), action: action.value,
        contact_group: group.value ? Number(group.value) : null,
        keyword_triggers: keywords.value.split(",").map((x) => x.trim()).filter(Boolean),
        priority: Number(priority.value) || 0,
        time_range_start: from.value || null, time_range_end: to.value || null,
      });
    });
    return { body: form, focus: name };
  });
}

async function viewSettingsRules() {
  current = null;
  await page("Quy tắc trả lời", async () => {
    const [rules, groups] = await Promise.all([api("/api/permissions/rules/"), api("/api/contact-groups/")]);
    const groupName = Object.fromEntries(groups.results.map((g) => [g.id, g.name]));
    const topPriority = Math.max(0, ...rules.results.map((r) => r.priority || 0));
    const save = async (id, body) => {
      try { await api(`/api/permissions/rules/${id}/`, { method: "PATCH", body }); toast("Đã lưu quy tắc."); viewSettingsRules(); }
      catch (e) { toast(e.message, "error"); }
    };
    const list = rules.results.length ? h("div", { class: "list" }, rules.results.map((r, i) => h("article", { class: "card stack rule-card", "data-rule": r.id },
      h("div", { class: "row" }, h("span", { class: "rule-order", text: "#" + (i + 1) }), h("strong", { class: "grow", text: r.name }), chip("ưu tiên " + r.priority), r.is_active ? chip("Đang bật", "ok") : chip("Tắt")),
      h("div", { class: "row small" }, chip(label("rule_action", r.action), r.action === "auto_reply" ? "info" : "warn"),
        r.contact_group ? chip("Nhóm: " + (groupName[r.contact_group] || r.contact_group)) : null,
        r.time_range_start ? chip(r.time_range_start.slice(0, 5) + "–" + r.time_range_end.slice(0, 5)) : null,
        (r.keyword_triggers || []).length ? chip("Từ khóa: " + r.keyword_triggers.join(", ")) : null),
      // A rule below an unconditional rule is never reached. Say so, and offer the one fix.
      r.shadowed_by ? h("div", { class: "banner warn small rule-shadow" },
        h("span", { class: "grow", text: "Quy tắc này không bao giờ chạy: “" + r.shadowed_by + "” đứng trên và đã nhận mọi tin nhắn." }),
        can("admin") ? h("button", { class: "btn small", text: "Đưa lên trên cùng", onclick: () => save(r.id, { priority: topPriority + 10 }) }) : null) : null,
      can("admin") ? h("div", { class: "row rule-actions" },
        h("button", { class: "btn small", text: "Sửa", onclick: async () => { const body = await ruleDialog(r, groupName, topPriority); if (body) save(r.id, body); } }),
        h("button", { class: "btn small ghost", onclick: async () => { try { await api(`/api/permissions/rules/${r.id}/`, { method: "PATCH", body: { is_active: !r.is_active } }); viewSettingsRules(); } catch (e) { toast(e.message, "error"); } }, text: r.is_active ? "Tắt" : "Bật" }),
        h("button", { class: "btn small ghost", onclick: async () => { if (!await askConfirm("Xóa quy tắc “" + r.name + "”?")) return; try { await api(`/api/permissions/rules/${r.id}/`, { method: "DELETE" }); viewSettingsRules(); } catch (e) { toast(e.message, "error"); } }, text: "Xóa" })) : null))) : empty("Chưa có quy tắc.");
    let form = null;
    if (can("admin")) {
      const name = h("input", { id: "rule_name", placeholder: "Ví dụ: Khách hàng hỏi giá cần duyệt" });
      const action = select("rule_action", L.rule_action, "need_approval");
      const group = select("rule_group", { "": "— Mọi liên hệ —", ...groupName }, "");
      const keywords = h("input", { id: "rule_keywords", placeholder: "giá, báo giá, hợp đồng" });
      // Đợt A: a new rule used to default to 10, below every built-in rule (100), so it was
      // never reached. Default above the highest rule the tenant already has.
      const priority = h("input", { id: "rule_priority", type: "number", value: String(topPriority + 10) });
      const add = h("button", { class: "btn primary block", text: "Thêm quy tắc" });
      add.addEventListener("click", async () => {
        if (!name.value.trim()) return toast("Cần đặt tên quy tắc.", "error");
        try {
          await api("/api/permissions/rules/", { method: "POST", body: { name: name.value, action: action.value, contact_group: group.value ? Number(group.value) : null, keyword_triggers: keywords.value.split(",").map((x) => x.trim()).filter(Boolean), priority: Number(priority.value) || 0 } });
          toast("Đã thêm quy tắc."); viewSettingsRules();
        } catch (e) { toast(e.message, "error"); }
      });
      form = h("div", { class: "card" }, h("h2", { text: "Thêm quy tắc" }), field("Tên", name), field("Hành động", action), field("Áp dụng cho nhóm", group), field("Từ khóa kích hoạt (phân cách bằng dấu phẩy)", keywords), field("Độ ưu tiên (số càng cao càng được xét trước)", priority),
        h("p", { class: "muted small", id: "rule-priority-hint", text: "Để nguyên số gợi sẵn thì quy tắc mới được xét trước mọi quy tắc đang có. Hạ số xuống dưới " + topPriority + " thì quy tắc cũ thắng và quy tắc mới có thể không bao giờ chạy." }),
        h("div", { class: "field" }, add));
    }
    return h("div", { class: "stack" },
      h("p", { class: "muted small", id: "rules-order-note", text: "AI xét các quy tắc theo thứ tự dưới đây, từ trên xuống, và dùng quy tắc ĐẦU TIÊN khớp với tin nhắn. Số ưu tiên càng cao càng đứng trên." }),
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
    parts.push(h("button", { class: "btn danger block", text: "Tạm dừng kết nối live", onclick: async () => { const reason = await askText("Lý do tạm dừng?"); if (reason) liveAction("pause", { reason }); } }));
  }
  if (can("owner") && en && en.status !== "revoked") {
    parts.push(h("button", { class: "btn ghost block", text: "Thu hồi xác nhận (xóa sự kiện chưa gửi)", onclick: async () => { if (await askConfirm("Thu hồi xác nhận? Sự kiện thật chưa gửi sẽ bị hủy.")) liveAction("revoke", { reason: "Chủ tài khoản thu hồi trong app" }); } }));
  }
  parts.push(h("h3", { text: "Rà soát trước khi live " + (lv.review.passed ? "— đạt" : "— chưa đạt") }), h("ul", { class: "stack plain" }, checks),
    h("p", { class: "muted small", text: "Kích hoạt và mở lại sau khi dừng do bộ phận vận hành thực hiện sau khi rà soát đạt và có văn bản Giám đốc phê duyệt." }));
  return h("div", { class: "card" }, ...parts);
}

async function viewSettingsAIVA() {
  current = { live: (ev) => { if (ev.type === "aiva.outbox_dead") viewSettingsAIVA(); } };
  // Đợt A: platform-only page. A renting customer who types the address lands on Cài đặt.
  if (!isPlatformStaff()) { location.hash = "#/settings"; return; }
  await page("Tích hợp AIVA", async () => {
    const [st, outbox, logs, lv] = await Promise.all([api("/api/integrations/aiva/status/"), can("admin") ? api("/api/integrations/aiva/outbox/?page_size=20") : { results: [] }, api("/api/integrations/aiva/exchanges/?page_size=20"), can("admin") ? api("/api/integrations/aiva/live/") : Promise.resolve(null)]);
    const modeText = { off: "Tắt — không trao đổi dữ liệu", sandbox: "Sandbox — chỉ dữ liệu demo", live: "Live — dữ liệu thật" }[st.mode];
    const rows = outbox.results.map((o) => h("tr", {},
      h("td", { text: o.event_type }), h("td", {}, chip(label("outbox", o.status), { sent: "ok", dead: "danger", failed: "warn" }[o.status] || "")),
      h("td", { text: String(o.attempts) }), h("td", { text: fmtTime(o.created_at) }),
      h("td", {}, can("admin") && (o.status === "dead" || o.status === "failed") ? h("button", { class: "btn small", onclick: async () => { try { await api(`/api/integrations/aiva/outbox/${o.id}/retry/`, { method: "POST" }); toast("Đã xếp lại để gửi."); viewSettingsAIVA(); } catch (e) { toast(e.message, "error"); } }, text: "Gửi lại" }) : null)));
    const logRows = logs.results.map((l) => h("tr", {},
      h("td", { text: l.direction === "inbound" ? "AIVA → Zalova" : "Zalova → AIVA" }), h("td", { text: l.event_type }),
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
