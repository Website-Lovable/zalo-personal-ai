/* Trợ lý Zalo AI admin UI — Pages without login: invite, login, password reset, pricing, register, verify email.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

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
  const form = h("form", { class: "stack" }, field("Tên đăng nhập", user), field("Tên hiển thị", name), pwField("Mật khẩu (tối thiểu 8 ký tự)", pass), err, btn);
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
function viewLogin(errorText, noticeText) {
  current = null;
  const user = h("input", { id: "username", autocomplete: "username", required: true });
  const pass = h("input", { id: "password", type: "password", autocomplete: "current-password", required: true });
  const btn = h("button", { class: "btn primary block", type: "submit", text: "Đăng nhập" });
  const err = h("div", { class: "banner danger small" + (errorText ? "" : " hidden"), text: errorText || "" });
  const notice = noticeText ? h("div", { class: "banner info small", id: "login-notice", text: noticeText }) : null;
  const form = h("form", { class: "stack" }, notice, field("Tên đăng nhập hoặc email", user), pwField("Mật khẩu", pass), err, btn);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    btn.disabled = true;
    try {
      const res = await fetch("/api/auth/login/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username: user.value, password: pass.value }) });
      const data = await res.json().catch(() => ({}));
      if (res.status === 403 && data.code === "email_not_verified") { btn.disabled = false; viewCheckEmail(data.email, data.detail); return; }
      if (!res.ok) throw new Error(res.status === 401 ? "Sai tên đăng nhập, email hoặc mật khẩu." : apiMessage(data));
      state.access = data.access; state.refresh = data.refresh; store.set("zai.refresh", data.refresh);
      await boot();
    } catch (e) {
      err.textContent = e.message; err.classList.remove("hidden"); btn.disabled = false;
    }
  });
  const logo = h("img", { class: "logo", src: "/static/dashboard/icons/zalova-mascot.webp", alt: "" });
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
  mount(h("div", { class: "login" }, h("div", { class: "card stack" }, logo, h("h1", { text: PRODUCT_NAME }), h("p", { class: "muted", text: "Đăng nhập để quản lý trợ lý trả lời tin nhắn." }), form, forgot, signupBox, legalLinks())));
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
  const form = h("form", { class: "stack" }, pwField("Mật khẩu mới (tối thiểu 8 ký tự)", pass), pwField("Nhập lại mật khẩu mới", pass2), msg, btn);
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
  const price = h("div", { class: "plan-price" }, h("strong", { text: plan.price_vnd ? fmtVnd(plan.price_vnd) : "0đ" }), h("span", { class: "muted small", text: plan.price_vnd ? " /tháng" : plan.free_days ? " miễn phí " + plan.free_days + " ngày" : " miễn phí" }));
  // Longer periods are only worth a line when they cost less than paying month by month.
  const deals = Object.entries(plan.month_prices || {}).filter(([m, total]) => Number(m) > 1 && total < plan.price_vnd * Number(m))
    .map(([m, total]) => m + " tháng " + fmtVnd(total));
  if (deals.length) price.appendChild(h("div", { class: "muted small plan-deals", text: "Trả dài hạn: " + deals.join(" · ") }));
  const items = h("ul", { class: "plan-features" }, [...limitLines(plan.limits), ...plan.features].map((t) => h("li", { text: t })));
  return h("div", { class: "card plan" + (o.selected ? " selected" : "") + (plan.code === "pro" ? " featured" : ""), "data-plan": plan.code, onclick: o.onclick || null },
    head, price, h("p", { class: "muted small", text: plan.tagline }),
    h("p", { class: "small plan-summary", text: limitLines(plan.limits).join(" · ") }), items, o.action || null);
}
// What the price list promises about paying. Either channel being live is enough to promise
// paying online; only with both off do we fall back to "we will contact you" (fixed 29/12:
// the note looked only at OnePay, so it denied SePay even when SePay was the live channel).
const payFree = (freeDays) => (freeDays
  ? "Gói Base miễn phí trong " + freeDays + " ngày kể từ ngày đăng ký. "
  : "Gói Base miễn phí không giới hạn thời gian. ");
// Added wherever the text promises a way back to Base: that way has an end when a limit is set.
const freeLimitText = (freeDays) => (freeDays
  ? " Gói Base miễn phí dùng được " + freeDays + " ngày kể từ ngày đăng ký; hết hạn AI tạm dừng tự trả lời, dữ liệu vẫn giữ."
  : "");
const PAY_SEPAY = "Nâng cấp Pro / Enterprise và thanh toán ngay bằng chuyển khoản ngân hàng: quét mã QR trong ứng dụng ngân hàng của bạn, hệ thống tự nhận và kích hoạt gói trong vài phút, không cần chờ ai liên hệ.";
const PAY_ONEPAY = "Nâng cấp Pro / Enterprise và thanh toán trực tuyến qua cổng OnePay: thẻ ATM / tài khoản ngân hàng nội địa, thẻ VISA / Mastercard / JCB, Apple Pay, Google Pay, Samsung Pay hoặc quét mã QR. Gói mới có hiệu lực ngay khi thanh toán thành công.";
const PAY_OFFLINE = "Gói Pro và Enterprise được kích hoạt sau khi chúng tôi liên hệ và xác nhận thanh toán.";
const payText = (onepay, sepay, freeDays) => payFree(freeDays) + (onepay && sepay
  ? PAY_ONEPAY + " Hoặc chuyển khoản ngân hàng qua mã QR, hệ thống tự nhận trong vài phút."
  : onepay ? PAY_ONEPAY : sepay ? PAY_SEPAY : PAY_OFFLINE);
const paymentNote = (onepay, sepay, freeDays) => h("p", { class: "muted small", id: "payment-note", text: payText(onepay, sepay, freeDays) });
// Real contact details of the service (SUPPORT_EMAIL / SUPPORT_PHONE on the server), or nothing.
function supportLine(support) {
  const sp = support || {};
  if (!sp.email && !sp.phone) return null;
  return h("p", { class: "muted small", id: "support-line" }, "Cần hỗ trợ? ",
    sp.email ? h("a", { href: "mailto:" + sp.email, text: sp.email }) : null, sp.email && sp.phone ? " · " : null,
    sp.phone ? h("a", { href: "tel:" + sp.phone.replace(/[^0-9+]/g, ""), text: sp.phone }) : null);
}
const legalLinks = () => h("p", { class: "center small muted" }, h("a", { href: "/dieu-khoan/", target: "_blank", rel: "noopener", text: "Điều khoản sử dụng" }), " · ",
  h("a", { href: "/bao-mat/", target: "_blank", rel: "noopener", text: "Chính sách bảo mật" }));
const trialText = (cfg) => (cfg.trial && cfg.trial.days
  ? "Tài khoản mới được dùng thử gói " + cfg.trial.tier_name + " " + cfg.trial.days + " ngày, không cần thẻ, không tự trừ tiền. Hết hạn tự về gói Base miễn phí." + freeLimitText(cfg.free_days) : "");
const fmtVnd = (n) => Number(n || 0).toLocaleString("vi-VN") + "đ";

async function viewPricing() {
  current = null;
  let cfg;
  try { cfg = await loadPlans(); } catch (e) { mount(h("div", { class: "login" }, h("div", { class: "card stack" }, h("h1", { text: "Bảng giá" }), h("p", { class: "muted", text: "Không tải được bảng giá. Vui lòng thử lại." }), backToLogin()))); return; }
  const myTier = state.tenant ? state.tenant.subscription_tier : null;
  // Logged in: the server's one buy rule decides which button shows (services.buy_state).
  const offers = state.me ? ((await api("/api/billing/status/").catch(() => null)) || {}).offers || {} : {};
  const cards = cfg.plans.map((p) => planCard(p, {
    badge: p.code === "pro" ? "Phổ biến" : myTier === p.code ? "Gói hiện tại" : null,
    action: state.me
      ? (["buy", "renew"].includes((offers[p.code] || {}).state) && can("owner") ? h("a", { class: "btn block primary", href: "#/checkout/" + p.code, text: offers[p.code].state === "renew" ? "Gia hạn" : "Nâng cấp ngay" }) : null)
      : cfg.signup_enabled
      ? h("a", { class: "btn block" + (p.code === "basic" ? " primary" : ""), href: "#/register?plan=" + p.code, text: p.code === "basic" ? "Dùng miễn phí" : "Đăng ký " + p.name })
      : null,
  }));
  mount(h("div", { class: "login wide" }, h("div", { class: "stack signup" },
    h("div", { class: "center stack" }, h("h1", { text: "Chọn gói phù hợp" }), h("p", { class: "muted", text: "Trợ lý AI trả lời tin nhắn Zalo thay bạn. Bắt đầu miễn phí, nâng cấp khi cần." })),
    h("div", { class: "plan-grid" }, cards),
    trialText(cfg) && !state.me ? h("div", { class: "banner info small", id: "trial-note", text: trialText(cfg) }) : null,
    paymentNote(cfg.online_payment, cfg.sepay_payment, cfg.free_days),
    supportLine(cfg.support),
    cfg.signup_enabled || state.me ? null : h("div", { class: "banner warn small", text: "Hiện chưa mở đăng ký trực tuyến. Vui lòng liên hệ chúng tôi để được tạo tài khoản." }),
    h("div", { class: "center" }, state.me ? h("a", { class: "small", href: "#/plan", text: "← Về Gói và thanh toán" }) : backToLogin()), legalLinks())));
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
  const after = (cfg.email_verification ? "Sau khi kích hoạt email" : "Ngay sau khi đăng ký");
  const onTrial = !!(cfg.trial && cfg.trial.days);
  const hintFor = (code) => baseHint(code) + freeLimitText(cfg.free_days);
  const baseHint = (code) => onTrial
    ? after + ", bạn được dùng thử gói " + cfg.trial.tier_name + " " + cfg.trial.days + " ngày. Không cần thẻ, không tự trừ tiền. "
      + (code === "basic" ? "Hết hạn tài khoản tự về gói Base miễn phí."
        : "Khi thấy cần dùng tiếp, vào Gói và thanh toán để mua gói " + cfg.plans.find((p) => p.code === code).name
          + (cfg.online_payment || cfg.sepay_payment ? " ngay trên web; những ngày dùng thử còn lại được cộng thêm." : "."))
    : code === "basic"
    ? "Bạn dùng gói Base miễn phí ngay sau khi kích hoạt email."
    : cfg.online_payment || cfg.sepay_payment
      ? "Bạn bắt đầu với gói Base miễn phí. Sau khi kích hoạt email, vào Gói và thanh toán để trả phí gói " + cfg.plans.find((p) => p.code === code).name + " ngay trên web, gói có hiệu lực trong vài phút."
      : "Bạn bắt đầu với gói Base miễn phí. Chúng tôi sẽ liên hệ để kích hoạt gói " + cfg.plans.find((p) => p.code === code).name + " sau khi xác nhận thanh toán.";
  const planHint = h("div", { class: "banner info small", text: hintFor(chosen) });
  drawPicker();

  const fullName = h("input", { id: "su_name", autocomplete: "name", required: true, maxlength: "150", placeholder: "Nguyễn Văn A" });
  const email = h("input", { id: "su_email", type: "email", autocomplete: "email", required: true, placeholder: "ten@congty.vn" });
  const phone = h("input", { id: "su_phone", type: "tel", autocomplete: "tel", required: true, placeholder: "0901 234 567" });
  const company = h("input", { id: "su_company", autocomplete: "organization", required: true, maxlength: "255", placeholder: "VD: Cửa hàng Hoa Mai" });
  const user = h("input", { id: "su_username", autocomplete: "username", required: true, maxlength: "150", pattern: "[A-Za-z0-9_.@+\\-]+", placeholder: "Không dấu, không dấu cách" });
  const pass = h("input", { id: "su_password", type: "password", autocomplete: "new-password", required: true, minlength: "8" });
  const pass2 = h("input", { id: "su_password2", type: "password", autocomplete: "new-password", required: true, minlength: "8" });
  const terms = h("input", { id: "su_terms", type: "checkbox", required: true });
  const ref = h("input", { id: "su_ref", autocomplete: "off", maxlength: "7", value: storedRef(), placeholder: "7 ký tự" });
  const refField = h("div", { class: storedRef() ? "" : "hidden" }, field("Mã giới thiệu, nếu có", ref));
  affiliateTerms().then((t) => refField.classList.toggle("hidden", !t.enabled)).catch(() => {});
  const err = h("div", { class: "banner danger small hidden" });
  const btn = h("button", { class: "btn primary block", type: "submit", text: "Tạo tài khoản" });
  const form = h("form", { class: "stack", novalidate: false },
    h("h2", { text: "2. Thông tin của bạn" }),
    field("Họ và tên", fullName), field("Email (để kích hoạt tài khoản)", email), field("Số điện thoại", phone),
    field("Tên doanh nghiệp / cửa hàng", company), field("Tên đăng nhập", user), refField,
    pwField("Mật khẩu (tối thiểu 8 ký tự)", pass), pwField("Nhập lại mật khẩu", pass2),
    h("label", { class: "check" }, terms, h("span", {}, "Tôi đồng ý với ", h("a", { href: "/dieu-khoan/", target: "_blank", rel: "noopener", text: "Điều khoản sử dụng" }), " và ", h("a", { href: "/bao-mat/", target: "_blank", rel: "noopener", text: "Chính sách bảo mật" }), ".")),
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
        plan: chosen, accept_terms: terms.checked, ref: ref.value.trim(),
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
    h("div", { class: "center stack" }, h("h1", { text: "Đăng ký " + PRODUCT_NAME }), h("p", { class: "muted", text: "Tạo tài khoản trong 1 phút. Không cần thẻ thanh toán." })),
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
    // Someone who picked Pro or Enterprise on the form lands on "Gói và thanh toán", where that
    // plan is waiting with its buy button, instead of on the dashboard (bug 29/12).
    location.hash = data.requested_tier ? "#/plan" : "#/";
    await boot();
    toast(data.requested_tier
      ? "Đã kích hoạt tài khoản. Gói " + (data.requested_tier_name || "") + " bạn chọn khi đăng ký đang chờ ở đây."
      : "Đã kích hoạt tài khoản. Chào mừng bạn!");
    return;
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
