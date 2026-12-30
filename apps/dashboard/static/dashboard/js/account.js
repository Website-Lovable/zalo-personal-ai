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

// "Thông tin của bạn": every signed-in person, whatever the role, manages the own account here.
function myProfileCard() {
  const me = state.me;
  // One box, stored like at signup: the first word, then the rest, so the name reads in order.
  const full = h("input", { id: "me_name", value: [me.first_name, me.last_name].filter(Boolean).join(" "), maxlength: "150", autocomplete: "name" });
  const phone = h("input", { id: "me_phone", type: "tel", value: me.phone || "", autocomplete: "tel" });
  const email = h("input", { id: "me_email", type: "email", value: me.email || "", autocomplete: "email" });
  const pass = h("input", { id: "me_email_password", type: "password", autocomplete: "current-password" });
  const passBox = h("div", { class: "hidden" }, pwField("Mật khẩu hiện tại (cần khi đổi email)", pass));
  const changed = () => email.value.trim().toLowerCase() !== (me.email || "").toLowerCase();
  email.addEventListener("input", () => passBox.classList.toggle("hidden", !changed()));
  const save = h("button", { class: "btn primary", type: "submit", text: "Lưu thông tin" });
  const form = h("form", { class: "stack" },
    field("Họ và tên", full), field("Số điện thoại", phone), field("Email (nhận liên kết khi quên mật khẩu)", email), passBox, h("div", { class: "row" }, save));
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault(); save.disabled = true;
    const [first, ...rest] = full.value.trim().split(/\s+/);
    const body = { first_name: first || "", last_name: rest.join(" "), phone: phone.value.trim() };
    if (changed()) { body.email = email.value.trim(); body.current_password = pass.value; }
    try { state.me = { ...state.me, ...await api("/api/auth/me/", { method: "PATCH", body }) }; toast("Đã lưu thông tin của bạn."); viewSettingsAccount(); }
    catch (e) { toast(e.message, "error"); save.disabled = false; }
  });
  return h("div", { class: "card stack", id: "my-profile" }, h("h2", { text: "Thông tin của bạn" }),
    h("p", { class: "muted small", text: "Tên đăng nhập: " + me.username + " · " + label("role", me.role) }), form);
}
function changePasswordCard() {
  const old = h("input", { id: "cp_old", type: "password", autocomplete: "current-password", required: true });
  const pass = h("input", { id: "cp_new", type: "password", autocomplete: "new-password", required: true, minlength: "8" });
  const again = h("input", { id: "cp_again", type: "password", autocomplete: "new-password", required: true, minlength: "8" });
  const err = h("div", { class: "banner danger small hidden", role: "alert" });
  const btn = h("button", { class: "btn primary", type: "submit", text: "Đổi mật khẩu" });
  const form = h("form", { class: "stack" }, pwField("Mật khẩu hiện tại", old), pwField("Mật khẩu mới (tối thiểu 8 ký tự)", pass), pwField("Nhập lại mật khẩu mới", again), err, h("div", { class: "row" }, btn));
  const fail = (text) => { err.textContent = text; err.classList.remove("hidden"); btn.disabled = false; };
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault(); err.classList.add("hidden");
    if (pass.value !== again.value) return fail("Hai mật khẩu mới không khớp.");
    btn.disabled = true;
    try {
      const r = await api("/api/auth/change-password/", { method: "POST", body: { current_password: old.value, new_password: pass.value } });
      state.access = r.access; state.refresh = r.refresh; store.set("zai.refresh", r.refresh);
      toast(r.detail); form.reset(); btn.disabled = false; state.dirty = false;
    } catch (e) { fail(e.message); }
    return undefined;
  });
  return h("details", { class: "card", id: "change-password" }, h("summary", { text: "Đổi mật khẩu" }), form);
}

async function viewSettingsAccount() {
  current = null;
  await page("Tài khoản & người dùng", async () => {
    const [tenant, users, plan, catalog, billing] = await Promise.all([
      api("/api/tenant/"),
      can("admin") ? api("/api/users/") : Promise.resolve({ results: [] }),
      api("/api/plan/"),
      loadPlans().catch(() => ({ plans: [] })),
      api("/api/billing/status/").catch(() => ({ online_payment: false })),
    ]);
    const name = h("input", { id: "tenant_name", value: tenant.name, disabled: can("owner") ? null : true });
    const ref = h("input", { id: "external_ref", value: tenant.external_ref || "", disabled: can("owner") ? null : true });
    const save = h("button", { class: "btn primary block", text: "Lưu" });
    save.addEventListener("click", async () => {
      try { state.tenant = await api("/api/tenant/", { method: "PATCH", body: ref.isConnected ? { name: name.value, external_ref: ref.value } : { name: name.value } }); toast("Đã lưu."); } catch (e) { toast(e.message, "error"); }
    });
    const tierLabel = TIER_NAME;
    const online = !!billing.online_payment || !!billing.sepay_online_payment;
    const usageBar = (used, max, label) => {
      const pct = max ? Math.min(100, Math.round((used / max) * 100)) : 0;
      const warn = pct >= 80;
      const bar = h("div", { class: "track" }, h("div", { class: "fill" + (warn ? " warn" : "") }));
      bar.querySelector(".fill").style.width = pct + "%";
      return h("div", { class: "bar-row" }, h("span", { class: "ellipsis", text: label }), bar, h("span", { class: "num", text: used + "/" + (max || "∞") }));
    };
    return h("div", { class: "stack" },
      myProfileCard(), changePasswordCard(),
      h("div", { class: "card" }, h("h2", { text: "Tổ chức" }), field("Tên doanh nghiệp / cửa hàng", name),
        // The CRS code only means something once the platform connected this customer to one.
        tenant.external_ref || isPlatformStaff() ? field("Mã tổ chức bên phần mềm quản lý khách", ref) : null,
        can("owner") ? save : h("p", { class: "muted small", text: "Chỉ chủ tài khoản được sửa." })),
      h("div", { class: "card" }, h("h2", { text: "Gói dịch vụ" }),
        h("div", { class: "row" }, h("strong", { text: tierLabel[plan.tier] || plan.tier }), chip(((catalog.plans.find((p) => p.code === plan.tier) || {}).price_label) || (plan.tier === "basic" ? "Miễn phí" : ""), plan.tier === "basic" ? "" : "ok"),
          plan.requested_tier && !online ? chip("Đã yêu cầu nâng cấp: " + (tierLabel[plan.requested_tier] || plan.requested_tier), "warn") : null),
        billing.paid_until ? h("p", { class: "small" }, h("span", { class: "muted", text: "Có hiệu lực đến: " }), h("strong", { text: new Date(billing.paid_until).toLocaleDateString("vi-VN") }),
          online && can("owner") && ["buy", "renew"].includes(((billing.offers || {})[plan.tier] || {}).state) ? h("a", { class: "btn small", style: "margin-left:8px", href: "#/checkout/" + plan.tier, text: "Gia hạn" }) : null) : null,
        h("div", { class: "bars", style: null }, Object.entries({ channels: "Kênh", users: "Người dùng", contacts: "Liên hệ", ai_turns_month: "Lượt AI/tháng" }).map(([k, lbl]) => usageBar(plan.usage[k] || 0, plan.limits["max_" + k], lbl)))),
      h("a", { class: "btn block primary", id: "plan-link", href: "#/plan", text: "Xem gói, nâng cấp và lịch sử thanh toán" }),
      users.results.length ? h("div", { class: "card" }, h("h2", { text: "Người dùng" }), h("div", { class: "list" }, users.results.map((u) => h("div", { class: "row small user-row" },
        h("strong", { class: "grow", text: u.username }), chip(label("role", u.role)), u.staff_ref ? chip("NV " + u.staff_ref, "info") : null, u.is_active ? null : chip("Đã khóa", "danger"), deleteUserButton(u, viewSettingsAccount))))) : null);
  });
}

// --- Online payment (OnePay) ----------------------------------------------------------
const ORDER_STATUS = { pending: ["Chờ thanh toán", "warn"], paid: ["Đã thanh toán", "ok"], failed: ["Không thành công", "danger"], expired: ["Hết hạn", ""] };
const TIER_NAME = { basic: "Base", pro: "Pro", enterprise: "Enterprise" };
// What this checkout really accepts. Listing OnePay's card and wallet methods while only the
// bank transfer is switched on promises things the buyer cannot do (UI review 29/12).
const PAY_METHODS = ["Thẻ ATM / Tài khoản ngân hàng nội địa (mọi ngân hàng Việt Nam)", "Thẻ tín dụng / ghi nợ VISA, Mastercard, JCB", "Apple Pay", "Google Pay", "Samsung Pay", "Quét mã QR bằng ứng dụng ngân hàng / ví"];
const SEPAY_STEPS = ["Quét mã QR bằng ứng dụng ngân hàng của bạn (mọi ngân hàng Việt Nam)", "Số tiền và nội dung chuyển khoản đã điền sẵn, bạn chỉ cần xác nhận", "Hoặc chuyển khoản tay theo số tài khoản và nội dung hiện ở bước sau", "Hệ thống tự nhận và kích hoạt gói, thường trong vài phút"];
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
    const onePayOk = !!billing.online_payment;
    const sePayOk = !!billing.sepay_online_payment;
    // Either channel being available is enough to show the checkout page; a tenant whose only
    // online option is SePay (OnePay still sandbox-gated, say) must not be sent back to the
    // "request an upgrade" fallback (bug found 28/12 testing real SePay payments).
    if (!onePayOk && !sePayOk) return h("div", { class: "card stack" }, h("p", { text: billing.reason || "Chưa hỗ trợ thanh toán trực tuyến." }), h("a", { class: "btn", href: "#/plan", text: "Gửi yêu cầu nâng cấp" }));
    const months = select("co_months", Object.fromEntries(billing.month_options.map((m) => [String(m), m + " tháng"])), "1");
    // The server's own totals: a longer period may cost less than month by month.
    const totalFor = (m) => (plan.month_prices || {})[m] || plan.price_vnd * Number(m);
    const total = h("strong", { class: "plan-price", text: fmtVnd(totalFor(months.value)) });
    months.addEventListener("change", () => { total.textContent = fmtVnd(totalFor(months.value)); });
    const err = h("div", { class: "banner danger small hidden" });
    const carried = ((billing.offers || {})[tier] || {}).carried_days || 0;
    const panel = h("div", { class: "stack" }, h("div", { class: "card stack" }, h("h2", { text: "Thông tin đơn hàng" }),
      h("dl", { class: "kv" },
        h("dt", { text: "Gói" }), h("dd", { text: plan.name + " · " + plan.price_label }),
        h("dt", { text: "Doanh nghiệp" }), h("dd", { text: state.tenant ? state.tenant.name : "" })),
      field("Thời hạn", months),
      carried > 0 ? h("p", { class: "small", id: "carried-days" }, "Phần còn lại của gói đang dùng được quy đổi thành ", h("strong", { text: carried + " ngày " + plan.name }), ", cộng thêm vào thời hạn bạn mua.") : null,
      h("div", { class: "row spread" }, h("span", { class: "muted", text: "Số tiền thanh toán" }), total),
      err,
      onePayOk ? h("button", { class: "btn primary block", id: "pay-onepay", text: "Thanh toán qua OnePay" }) : null,
      onePayOk ? h("p", { class: "muted small", text: "Bạn sẽ được chuyển sang trang thanh toán bảo mật của OnePay. Chúng tôi không lưu thông tin thẻ của bạn." }) : null));
    const btn = onePayOk ? panel.querySelector("#pay-onepay") : null;
    if (btn) btn.addEventListener("click", async () => {
      btn.disabled = true; err.classList.add("hidden");
      try {
        const r = await api("/api/billing/checkout/", { method: "POST", body: { tier, months: Number(months.value) } });
        btn.textContent = "Đang chuyển sang cổng thanh toán…";
        location.href = r.redirect_url;
      } catch (e) { err.textContent = e.message; err.classList.remove("hidden"); btn.disabled = false; }
    });
    if (sePayOk) {
      // When OnePay is not available, bank transfer is the only way to pay: it gets the primary
      // button and leads, instead of reading as a fallback under a button that is not there
      // (UI review 29/12).
      const only = !onePayOk;
      const sepayBtn = h("button", { class: "btn block" + (only ? " primary" : ""), id: "pay-sepay",
        text: only ? "Thanh toán bằng chuyển khoản (quét mã QR)" : "Chuyển khoản qua SePay (ACB)" });
      sepayBtn.addEventListener("click", async () => {
        sepayBtn.disabled = true; err.classList.add("hidden");
        try {
          const r = await api("/api/billing/checkout/", { method: "POST", body: { tier, months: Number(months.value), provider: "sepay" } });
          panel.replaceChildren(sepayTransferCard(r.order, r.bank_transfer));
          window.scrollTo(0, 0);
        } catch (e) { err.textContent = e.message; err.classList.remove("hidden"); sepayBtn.disabled = false; }
      });
      panel.appendChild(h("div", { class: "card stack" }, h("p", { class: "muted small", text: only
        ? "Quét mã QR bằng ứng dụng ngân hàng của bạn. Hệ thống tự nhận và kích hoạt gói trong vài phút, không cần chờ ai liên hệ."
        : "Hoặc chuyển khoản trực tiếp, hệ thống tự nhận và kích hoạt gói trong ít phút." }), sepayBtn));
    }
    return h("div", { class: "stack" },
      onePayOk && billing.sandbox ? h("div", { class: "banner warn small", text: "Cổng thanh toán đang ở chế độ THỬ NGHIỆM (sandbox OnePay): dùng thẻ test, không trừ tiền thật." }) : null,
      panel,
      h("div", { class: "card" },
        h("h2", { text: onePayOk ? "Phương thức thanh toán hỗ trợ" : "Thanh toán thế nào" }),
        h("ul", { class: "plan-features" }, (onePayOk ? PAY_METHODS : SEPAY_STEPS).map((t) => h("li", { text: t })))),
      h("a", { class: "small", href: "#/pricing", text: "← Quay lại bảng giá" }));
  });
}

// SePay bank-transfer instructions after checkout: QR + account + the exact content to use,
// with a manual "I paid, check now" button (the webhook settles it automatically; this button
// is just so the buyer doesn't have to wait for the next scheduled poll on the result page).
function sepayTransferCard(order, bank) {
  const checkBtn = h("button", { class: "btn primary block", text: "Tôi đã chuyển khoản — kiểm tra" });
  const checkErr = h("div", { class: "banner danger small hidden" });
  checkBtn.addEventListener("click", () => { location.hash = "#/billing/result/" + order.order_code; });
  return h("div", { class: "card stack" },
    h("h2", { text: "Chuyển khoản qua SePay" }),
    h("p", { class: "muted small", text: "Chuyển đúng số tiền và đúng nội dung bên dưới. Hệ thống tự nhận và kích hoạt gói, thường trong vài phút." }),
    h("img", { src: bank.qr_url, alt: "Mã QR chuyển khoản", style: "max-width:260px;width:100%;align-self:center" }),
    h("dl", { class: "kv" },
      h("dt", { text: "Ngân hàng" }), h("dd", { text: bank.bank_name }),
      h("dt", { text: "Số tài khoản" }), h("dd", { text: bank.account_number }),
      bank.account_holder ? h("dt", { text: "Chủ tài khoản" }) : null, bank.account_holder ? h("dd", { text: bank.account_holder }) : null,
      h("dt", { text: "Số tiền" }), h("dd", {}, h("strong", { text: fmtVnd(bank.amount_vnd) })),
      h("dt", { text: "Nội dung chuyển khoản" }), h("dd", {}, h("strong", { text: bank.content })),
      h("dt", { text: "Mã đơn hàng" }), h("dd", { text: order.order_code })),
    h("p", { class: "muted small", text: "Nhập đúng nội dung \"" + bank.content + "\" (sao chép từ mã QR hoặc gõ tay) để hệ thống khớp đúng đơn hàng. Chuyển sai nội dung hoặc sai số tiền sẽ cần chúng tôi xử lý tay." }),
    checkErr, checkBtn);
}

async function viewBillingResult(code) {
  current = null;
  await page("Kết quả thanh toán", async () => {
    if (code === "invalid") return h("div", { class: "card stack" }, h("div", { class: "banner danger", text: "Không xác thực được kết quả thanh toán. Nếu tài khoản đã bị trừ tiền, vui lòng liên hệ chúng tôi kèm thời điểm thanh toán." }), h("a", { class: "btn", href: "#/plan", text: "Về Gói và thanh toán" }));
    let o = await api("/api/billing/orders/" + encodeURIComponent(code) + "/");
    for (let i = 0; i < 5 && o.status === "pending"; i++) { await new Promise((r) => setTimeout(r, 3000)); o = await api("/api/billing/orders/" + encodeURIComponent(code) + "/"); }
    if (o.status === "paid") { try { state.tenant = await api("/api/tenant/"); } catch (e) { /* keep old */ } }
    const [text, kind] = ORDER_STATUS[o.status] || [o.status, ""];
    const providerName = o.provider === "sepay" ? "SePay" : "OnePay";
    return h("div", { class: "card stack" },
      h("div", { class: "banner " + (o.status === "paid" ? "ok" : o.status === "pending" ? "warn" : "danger") },
        h("strong", { text: o.status === "paid" ? "Thanh toán thành công! " : o.status === "pending" ? "Đang chờ xác nhận từ " + providerName + ". " : "Thanh toán không thành công. " }),
        o.status === "paid" ? "Gói " + (TIER_NAME[o.tier] || o.tier) + " đã được kích hoạt." : o.response_message || ""),
      h("dl", { class: "kv" },
        h("dt", { text: "Mã đơn hàng" }), h("dd", { text: o.order_code }),
        h("dt", { text: "Gói" }), h("dd", { text: (TIER_NAME[o.tier] || o.tier) + " · " + o.months + " tháng" }),
        h("dt", { text: "Số tiền" }), h("dd", { text: fmtVnd(o.amount_vnd) }),
        h("dt", { text: "Trạng thái" }), h("dd", {}, chip(text, kind), o.sandbox ? chip("thử nghiệm", "info") : null),
        o.provider_txn_no ? h("dt", { text: "Mã giao dịch " + providerName }) : null, o.provider_txn_no ? h("dd", { text: o.provider_txn_no }) : null,
        o.period_end ? h("dt", { text: "Hiệu lực đến" }) : null, o.period_end ? h("dd", { text: new Date(o.period_end).toLocaleDateString("vi-VN") }) : null),
      h("div", { class: "row" },
        o.status === "paid" ? null : h("a", { class: "btn primary", href: "#/checkout/" + o.tier, text: "Thử thanh toán lại" }),
        h("a", { class: "btn", href: "#/plan", text: "Về Gói và thanh toán" })));
  });
}
