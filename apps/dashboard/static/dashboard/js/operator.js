/* Trợ lý Zalo AI admin UI — Operator Console (staff only).
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

const IMP_MINUTES_TEXT = "một phiên ngắn (mặc định 30 phút)";

async function viewOperator() {
  current = null;
  await page("Quản trị nền tảng", async () => {
    const data = await api("/api/operator/tenants/");
    const rows = (data.results || []);

    // Create tenant form
    const inTenant = h("input", { id: "op_tenant_name", type: "text", placeholder: "VD: Công ty ABC" });
    const inUser = h("input", { id: "op_username", type: "text", placeholder: "VD: abc_owner" });
    const inEmail = h("input", { id: "op_email", type: "email", placeholder: "owner@example.com (tuỳ chọn)" });
    const inPass = h("input", { id: "op_password", type: "password", placeholder: "Tối thiểu 8 ký tự" });
    const selTier = select("op_tier", { basic: "Base (miễn phí)", pro: "Pro", enterprise: "Enterprise" }, "basic");
    // Đợt A: a paying customer's plan is never changed by a stray click on a dropdown.
    // Choosing only stages the change; it takes the "Lưu gói" button and a confirmation.
    const tierCell = (t) => {
      const sel = select("tier_" + t.id, { basic: "Base", pro: "Pro", enterprise: "Enterprise" }, t.tier, { "aria-label": "Gói của " + t.name, class: "tier-select" });
      const save = h("button", { class: "btn small primary hidden", id: "tier-save-" + t.id, text: t.trial && t.trial.active ? "Chốt gói đã mua" : "Lưu gói", "aria-label": "Lưu gói mới cho " + t.name });
      const sync = () => save.classList.toggle("hidden", sel.value === t.tier && !(t.trial && t.trial.active));
      sel.addEventListener("change", sync);
      save.addEventListener("click", async () => {
        const name = sel.options[sel.selectedIndex].text;
        if (!await askConfirm((sel.value === t.tier ? `Chốt gói ${name} cho “${t.name}”, không còn là dùng thử?` : `Đổi gói của “${t.name}” từ ${TIER_NAME[t.tier] || t.tier} sang ${name}?`) + `\n\nViệc này đổi số tiền khách phải trả và hạn mức của họ. Chỉ đổi sau khi đã xác nhận thanh toán.`, { okText: "Đổi gói" })) { sel.value = t.tier; sync(); return; }
        try { await api(`/api/operator/tenants/${t.id}/`, { method: "PATCH", body: { tier: sel.value } }); toast("Đã đổi gói."); viewOperator(); }
        catch (e) { toast(e.message, "error"); sel.value = t.tier; sync(); }
      });
      sync();
      return h("td", { "data-label": "Gói", class: "tier-cell" }, h("div", { class: "row" }, sel, save),
        t.trial && t.trial.active ? h("div", {}, chip("Dùng thử, còn " + t.trial.days_left + " ngày", "info")) : null,
        t.requested_tier ? h("div", {}, chip("Yêu cầu: " + ({ pro: "Pro", enterprise: "Enterprise" }[t.requested_tier] || t.requested_tier), "warn")) : null,
        giftChip(t),
        t.self_signup ? h("div", { class: "muted small", text: "Tự đăng ký" }) : null);
    };
    // Disable = soft: users cannot log in and the AI stops replying, data and Zalo sessions are kept.
    const setActive = async (t, active) => {
      const msg = active
        ? `Kích hoạt lại “${t.name}”?\n\nNgười dùng đăng nhập lại được và AI tiếp tục tự trả lời.`
        : `Vô hiệu hóa “${t.name}”?\n\nNgười dùng của tenant này không đăng nhập được và AI ngừng tự trả lời ngay. Dữ liệu và kết nối Zalo được giữ nguyên, có thể kích hoạt lại bất cứ lúc nào.`;
      if (!await askConfirm(msg)) return;
      try { await api(`/api/operator/tenants/${t.id}/`, { method: "PATCH", body: { is_active: active } }); toast(active ? "Đã kích hoạt lại " + t.name + "." : "Đã vô hiệu hóa " + t.name + "."); viewOperator(); }
      catch (e) { toast(e.message, "error"); }
    };
    // Delete = permanent: the tenant with all users, channels, contacts and conversations.
    const deleteTenant = async (t) => {
      if (!await askConfirm(`XÓA HẲN tenant “${t.name}”?\n\nToàn bộ dữ liệu sẽ bị xóa vĩnh viễn và KHÔNG khôi phục được: ${t.users} người dùng, ${t.channels} kênh Zalo (phiên Zalo sẽ bị dừng), liên hệ, hội thoại, tin nhắn.\n\nNếu chỉ muốn tạm dừng, hãy bấm "Vô hiệu hóa".`)) return;
      const typed = await askText(`Để xác nhận, gõ lại đúng tên tenant: ${t.name}`, "");
      if (typed === null) return;
      if (typed.trim() !== t.name.trim()) { toast("Tên tenant không khớp, chưa xóa.", "error"); return; }
      try { await api(`/api/operator/tenants/${t.id}/`, { method: "DELETE", body: { confirm_name: typed.trim() } }); toast("Đã xóa tenant " + t.name + "."); viewOperator(); }
      catch (e) { toast(e.message, "error"); }
    };
    // Read-only look at the customer's own UI. No password of theirs is used or changed.
    const viewAs = async (t) => {
      if (!await askConfirm(`Xem giao diện của “${t.name}” với tư cách khách?\n\nBạn sẽ thấy đúng màn hình và dữ liệu riêng tư của họ trong ${IMP_MINUTES_TEXT}, ở chế độ CHỈ ĐỌC: không gửi tin Zalo, không đổi cài đặt, không xóa, không thanh toán. Lần vào và lần thoát đều được ghi nhật ký.`, { okText: "Xem với tư cách khách" })) return;
      try { await enterImpersonation(t); }
      catch (e) { toast(e.message, "error"); }
    };
    // Đợt A: "Xóa" no longer stands next to the everyday buttons — it lives behind a fold.
    const actionsCell = (t) => t.protected
      ? h("td", { class: "muted small", "data-label": "Thao tác", text: "Tài khoản quản trị" })
      : h("td", { "data-label": "Thao tác" }, h("div", { class: "row" },
          t.is_active
            ? h("button", { class: "btn small ghost", text: "Vô hiệu hóa", "aria-label": "Vô hiệu hóa " + t.name, onclick: () => setActive(t, false) })
            : h("button", { class: "btn small", text: "Kích hoạt lại", "aria-label": "Kích hoạt lại " + t.name, onclick: () => setActive(t, true) }),
          h("button", { class: "btn small ghost", text: "Xem với tư cách khách", "aria-label": "Xem giao diện của " + t.name + " với tư cách khách", onclick: () => viewAs(t) }),
          h("a", { class: "btn small ghost", href: `#/operator/tenants/${t.id}/skills`, text: "Kỹ năng AI", "aria-label": "Kỹ năng AI của " + t.name })),
        operatorMoneyButtons(t, viewOperator),
        h("details", { class: "danger-zone small", id: "danger-" + t.id },
          h("summary", { text: "Thao tác nguy hiểm" }),
          h("div", { class: "row" },
            h("button", { class: "btn small danger", text: "Xóa hẳn tài khoản này", "aria-label": "Xóa hẳn " + t.name, onclick: () => deleteTenant(t) }))));
    // "Lượt AI" = turns on this month's quota (apps/billing/usage.py); null limit = unlimited.
    const aiTurnsCell = (t) => {
      const u = t.ai_turns;
      if (!u || u.limit === null) return h("td", { "data-label": "Lượt AI", class: "muted small", text: u ? "Không giới hạn" : "—" });
      return h("td", { "data-label": "Lượt AI" }, h("span", { text: fmtNum(u.used) + "/" + fmtNum(u.limit) }),
        u.over ? h("div", {}, chip("Đã hết lượt", "danger")) : null);
    };
    const createBtn = h("button", { class: "btn primary", text: "Tạo tenant & tài khoản" });
    const createForm = h("form", { class: "stack" },
      field("Tên tổ chức / doanh nghiệp", inTenant),
      field("Tên đăng nhập chủ tài khoản", inUser),
      field("Email (tuỳ chọn)", inEmail),
      pwField("Mật khẩu tạm thời", inPass),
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
      operatorTabs("tenants"),
      h("div", { class: "card" },
        h("h2", { text: "Tạo tenant mới" }),
        h("p", { class: "muted small", text: "Khởi tạo tổ chức mới và tài khoản chủ sở hữu (owner) của họ." }),
        createForm),
      h("div", { class: "card" },
        h("h2", { text: "Danh sách tenants" }),
        h("p", { class: "muted small", text: "Hiển thị " + rows.length + "/" + data.count + " tenants." }),
        // Đợt A: "stack-table" turns every row into a card on a phone, labels and all, so the
        // action buttons can no longer fall off the right-hand edge of the screen.
        h("div", { class: "table-wrap" },
          h("table", { class: "data-table stack-table", id: "tenants-table" },
            h("thead", {}, h("tr", {}, h("th", { text: "Tên" }), h("th", { text: "Liên hệ" }), h("th", { text: "Gói" }), h("th", { text: "Lượt AI tháng này" }), h("th", { text: "Kênh" }), h("th", { text: "Users" }), h("th", { text: "Ngày tạo" }), h("th", { text: "Trạng thái" }), h("th", { text: "Thao tác" }))),
            h("tbody", {}, ...rows.map((t) => h("tr", {},
              h("td", { class: "row-title" }, h("strong", { text: t.name }), h("br", {}), h("span", { class: "muted small", text: "/" + t.slug })),
              h("td", { "data-label": "Liên hệ" }, h("span", { text: t.owner_name || "—" }), t.owner_phone ? h("br", {}) : null, t.owner_phone ? h("span", { class: "muted small", text: t.owner_phone }) : null, t.owner_email ? h("br", {}) : null, t.owner_email ? h("span", { class: "muted small", text: t.owner_email }) : null),
              tierCell(t),
              aiTurnsCell(t),
              h("td", { "data-label": "Kênh", text: t.channels }), h("td", { "data-label": "Người dùng", text: t.users }),
              h("td", { class: "muted small", "data-label": "Ngày tạo", text: t.created_at ? t.created_at.slice(0, 10) : "" }),
              h("td", { "data-label": "Trạng thái" }, t.is_active ? chip("Đang dùng", "ok") : chip("Đã vô hiệu hóa", "danger")),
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
    h("td", {}, chip(...(PAY_STATUS[o.status] || [o.status, ""])), confirmOrderButton(o, viewOperator), o.response_code && o.status !== "paid" ? h("div", { class: "muted small", text: "Mã " + o.response_code + (o.response_message ? ": " + o.response_message : "") }) : null),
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
    h("p", { class: "muted small", text: "Đơn thanh toán của tất cả tài khoản. Đơn chưa trả có nút xác nhận tay khi bạn đã thấy tiền về. Hệ thống không lưu thông tin thẻ (thẻ nhập trên trang OnePay)." }),
    h("div", { class: "row" }, statusSel, h("div", { class: "grow" }, search)),
    summary, body);
}

// --- KPI và hiệu quả (bộ não V4.4 mục 11-12) ----------------------------------------

// --- Quản trị nền tảng: tabs + Sức khỏe nền tảng (V6.0 GĐ4) ---------------------------------
// The operator area is separate from a tenant's own Cài đặt: it is only in the menu of platform
// staff (is_staff) and covers every tenant.
function operatorTabs(active) {
  const tab = (key, href, text) => h("a", { class: "btn small" + (active === key ? " primary" : " ghost"), href, "aria-current": active === key ? "page" : null, text });
  return h("div", { class: "row tabs", role: "tablist" },
    tab("tenants", "#/operator", "Khách hàng"),
    tab("plans", "#/operator/plans", "Bảng giá"),
    tab("money", "#/operator/money", "Thu tiền"),
    tab("monitor", "#/operator/monitor", "Theo dõi"),
    tab("health", "#/operator/health", "Sức khỏe"));
}

async function viewOperatorHealth() {
  current = null;
  await page("Quản trị nền tảng", async () => {
    const d = await api("/api/ops/platform/");
    const m = d.machines, b = d.backup, sc = d.sidecar;
    const line = (title, lv, text) => h("div", { class: "list-item row", "data-level": lv },
      h("strong", { class: "grow", text: title }), h("span", { class: "small", text }), levelChip(lv));
    // Đợt A: an incident card is a way in, not a dead end — it opens that customer on
    // Theo dõi and offers to read the health numbers again.
    const tenants = d.tenants.length
      ? h("div", { class: "list" }, d.tenants.map((t) => h("div", { class: "card list-item", "data-level": "bad" },
          h("div", { class: "row spread" }, h("strong", { text: t.name }), t.failed_24h ? chip(t.failed_24h + " tin lỗi 24h", "warn") : null),
          ...t.channels_down.map((c) => h("p", { class: "small", text: "• " + c.name + ": " + c.problem + (c.since ? " (từ " + fmtTime(c.since) + ")" : "") })),
          h("div", { class: "row" },
            h("a", { class: "btn small", href: "#/operator/monitor?q=" + encodeURIComponent(t.slug || t.name), text: "Mở khách này" }),
            h("button", { class: "btn small ghost", text: "Kiểm tra lại", onclick: () => viewOperatorHealth() })))))
      : empty("Không có tài khoản nào đang có kênh hỏng hoặc tin lỗi.");
    const machineName = m.node_named ? (m.leader || "không có") : (m.leader ? "Máy này (chưa đặt tên trong cấu hình)" : "không có");
    return h("div", { class: "stack" },
      operatorTabs("health"),
      h("div", { class: "card stack" },
        h("div", { class: "row spread" }, h("h2", { text: "Dịch vụ chung" }),
          h("button", { class: "btn small ghost", id: "op-health-refresh", text: "Kiểm tra lại", onclick: () => viewOperatorHealth() })),
        h("div", { class: "list" },
          line("Máy đang phục vụ", m.level, machineName + (m.cluster ? " · chế độ hai máy" : " · một máy")),
          line("Bộ xử lý nền (chạy việc theo lịch)", m.worker_level, m.worker_seconds === null ? "chưa thấy hoạt động" : "báo cách đây " + m.worker_seconds + " giây"),
          line("Bộ kết nối Zalo cá nhân", sc.level, sc.level === "off" ? "không dùng" : sc.reachable ? sc.sessions + " phiên" + (sc.active === false ? " · dự phòng" : "") : "không liên lạc được"),
          line("Sao lưu gần nhất", b.level, b.at ? ago(b.at) : "chưa ghi nhận")),
        h("p", { class: "muted small", text: m.standby_note })),
      h("div", { class: "card stack" }, h("h2", { text: "Tài khoản đang có sự cố" }), tenants));
  });
}

// --- Operator Console › Theo dõi khách thuê (tenant monitoring) --------------------------
const MON_LEVEL = { bad: ["Sự cố", "danger"], warn: ["Chú ý", "warn"], idle: ["Không hoạt động", ""], ok: ["Tốt", "ok"], off: ["Đã tắt", ""] };
async function viewOperatorMonitor(q) {
  current = null;
  await page("Quản trị nền tảng", async () => {
    const data = await api("/api/ops/tenants/");
    const sm = data.summary;
    const filterSel = select("mon_filter", { "": "Tất cả (" + sm.total + ")", bad: "Sự cố (" + (sm.bad || 0) + ")", warn: "Chú ý (" + (sm.warn || 0) + ")", idle: "Không hoạt động (" + (sm.idle || 0) + ")", ok: "Tốt (" + (sm.ok || 0) + ")", off: "Đã tắt (" + (sm.off || 0) + ")" }, "", { "aria-label": "Lọc theo trạng thái" });
    // Đợt A: "#/operator/monitor?q=..." opens straight on one customer, so the incident
    // card on the Sức khỏe tab leads somewhere.
    const search = h("input", { type: "search", value: q ? decodeURIComponent(q) : "", placeholder: "Tìm tên / mã", "aria-label": "Tìm khách thuê" });
    const body = h("div", {});
    const renderList = () => {
      let rows = data.results;
      if (filterSel.value) rows = rows.filter((r) => r.level === filterSel.value);
      const q = search.value.trim().toLowerCase();
      if (q) rows = rows.filter((r) => r.name.toLowerCase().includes(q) || r.slug.toLowerCase().includes(q));
      body.replaceChildren(rows.length ? h("div", { class: "monitor-list" }, rows.map((r) => {
        const [lvText, lvKind] = MON_LEVEL[r.level] || [r.level, ""];
        const usageBars = Object.entries({ channels: "Kênh", users: "Users", contacts: "LH" }).map(([k, lbl]) => {
          const used = r.usage[k] || 0, max = r.limits[k];
          if (!max) return null;
          const pct = Math.min(100, Math.round(used * 100 / max));
          const bar = h("div", { class: "mini-bar" }, h("div", { class: "mini-fill" + (pct >= 80 ? " warn" : "") }));
          bar.querySelector(".mini-fill").style.width = pct + "%";
          return h("div", { class: "mini-usage", title: lbl + ": " + used + "/" + max }, h("span", { class: "mini-label", text: lbl }), bar);
        }).filter(Boolean);
        return h("div", { class: "card monitor-card", "data-level": r.level },
          h("div", { class: "row spread" },
            h("div", { class: "monitor-name" },
              h("strong", { text: r.name }),
              h("span", { class: "muted small", text: "/" + r.slug })),
            h("div", { class: "row", style: "gap:6px" }, chip(lvText, lvKind), chip(TIER_NAME[r.tier] || r.tier, r.tier === "basic" ? "" : "ok"),
              r.requested_tier ? chip("↑ " + (TIER_NAME[r.requested_tier] || r.requested_tier), "warn") : null)),
          h("div", { class: "monitor-reason small", text: r.reason }),
          h("div", { class: "row spread monitor-stats" },
            h("div", { class: "row mini-bars" }, ...usageBars),
            h("div", { class: "row small muted", style: "gap:10px" },
              h("span", { text: "7d: " + fmtNum(r.messages_7d) + " tin" }),
              r.last_message_at ? h("span", { text: "Cuối: " + ago(r.last_message_at) }) : h("span", { text: "Chưa có tin" }),
              r.failed_24h ? h("span", { class: "danger-text", text: r.failed_24h + " lỗi" }) : null)));
      })) : empty("Không có khách thuê nào khớp bộ lọc."));
    };
    filterSel.addEventListener("change", renderList);
    search.addEventListener("input", debounce(renderList, 200));
    renderList();
    return h("div", { class: "stack" },
      operatorTabs("monitor"),
      h("div", { class: "value-grid" },
        h("div", { class: "value-tile" }, h("span", { class: "value", text: sm.total }), h("span", { class: "label", text: "Tổng khách thuê" })),
        h("div", { class: "value-tile" }, h("span", { class: "value" + (sm.bad ? " danger-text" : ""), text: sm.bad || 0 }), h("span", { class: "label", text: "Sự cố" })),
        h("div", { class: "value-tile" }, h("span", { class: "value" + (sm.warn ? " warn-text" : ""), text: sm.warn || 0 }), h("span", { class: "label", text: "Chú ý" })),
        h("div", { class: "value-tile" }, h("span", { class: "value", text: sm.ok || 0 }), h("span", { class: "label", text: "Tốt" })),
      ),
      sm.upgrade_requests ? h("div", { class: "banner warn small", text: sm.upgrade_requests + " khách thuê đang yêu cầu nâng cấp gói." }) : null,
      h("div", { class: "row", style: "gap:8px" }, filterSel, h("div", { class: "grow" }, search)),
      body);
  });
}
