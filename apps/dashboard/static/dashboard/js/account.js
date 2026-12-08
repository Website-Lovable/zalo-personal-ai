/* Trợ lý Zalo AI admin UI — Tài khoản, gói dịch vụ và thanh toán OnePay.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

// Owner only; the owner account and yourself cannot be deleted (server enforces it too).
const canDeleteUser = (u) => can("owner") && u.role !== "owner" && !(state.me && state.me.id === u.id);
const deleteUserButton = (u, after) => canDeleteUser(u) ? h("button", { class: "btn small ghost danger-text", text: "Xóa", onclick: async () => {
  if (!await askConfirm(`Xóa người dùng “${u.username}”?\n\nNgười này sẽ không đăng nhập được nữa. Hội thoại và lịch sử thao tác vẫn được giữ.`)) return;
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
