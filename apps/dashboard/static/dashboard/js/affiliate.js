/* "Giới thiệu bạn bè": remembering a referral link, and the referrer's own page.
 * Classic script (no build step): top-level names are shared. */
"use strict";

const REF_KEY = "zai.ref";
const REF_RE = /^[23456789ABCDEFGHJKMNPQRSTUVWXYZ]{7}$/;
let affiliateTermsCache = null;
function affiliateTerms() {
  if (!affiliateTermsCache) affiliateTermsCache = fetch("/api/affiliate/program/").then((r) => (r.ok ? r.json() : Promise.reject(r))).catch((e) => { affiliateTermsCache = null; throw e; });
  return affiliateTermsCache;
}

// The code is kept in a cookie and in localStorage: a visitor often comes back days later, and
// in-app browsers drop one or the other.
function storedRef() {
  const cookie = (document.cookie.match(/(?:^|; )zai_ref=([^;]+)/) || [])[1];
  if (cookie && REF_RE.test(cookie)) return cookie;
  try {
    const saved = JSON.parse(store.get(REF_KEY) || "null");
    if (saved && saved.until > Date.now() && REF_RE.test(saved.code)) return saved.code;
  } catch (e) { /* unreadable: ignore */ }
  return "";
}
function rememberRef() {
  const code = String(new URLSearchParams(location.search).get("ref") || "").trim().toUpperCase();
  if (!REF_RE.test(code)) return;
  affiliateTerms().then((t) => {
    if (!t.enabled) return;
    const age = t.cookie_days * 86400;
    document.cookie = "zai_ref=" + code + "; max-age=" + age + "; path=/; SameSite=Lax" + (location.protocol === "https:" ? "; Secure" : "");
    store.set(REF_KEY, JSON.stringify({ code, until: Date.now() + age * 1000 }));
    return fetch("/api/affiliate/click/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) });
  }).catch(() => {});
}
rememberRef();

const affiliateRule = (t) => "Bạn nhận " + t.rate_percent + "% số tiền khách thực trả (chưa gồm VAT) cho mọi lần thanh toán trong " + t.window_months +
  " tháng kể từ khi họ đăng ký. Khoản được chi ngày " + t.payout_day + " tháng sau, khi đã qua " + t.hold_days + " ngày chờ hoàn tiền. Không tự giới thiệu chính mình.";

function payeeForm(payee) {
  const input = (id, value, attrs) => h("input", { id, type: "text", value: value || "", required: true, ...(attrs || {}) });
  const name = input("pe_name", payee.full_name, { autocomplete: "name", maxlength: "150" });
  const tax = input("pe_tax", payee.tax_id, { maxlength: "20" });
  const bank = input("pe_bank", payee.bank_name, { maxlength: "100" });
  const account = input("pe_account", payee.bank_account, { maxlength: "30", inputmode: "numeric" });
  const holder = input("pe_holder", payee.account_holder, { maxlength: "150" });
  const declared = h("input", { id: "pe_declared", type: "checkbox", checked: payee.declared ? true : null });
  const btn = h("button", { class: "btn primary", type: "submit", text: "Lưu hồ sơ nhận tiền" });
  const form = h("form", { class: "card stack", id: "payee-form" }, h("h2", { text: "Hồ sơ nhận tiền" }),
    h("p", { class: "muted small", text: "Chỉ dùng để chuyển hoa hồng cho bạn. Số CCCD và số tài khoản được mã hóa khi lưu." }),
    field("Họ và tên", name), field("Số CCCD hoặc mã số thuế", tax), field("Ngân hàng", bank), field("Số tài khoản", account), field("Chủ tài khoản", holder),
    h("label", { class: "check" }, declared, h("span", { text: "Tôi cam kết thông tin trên là đúng." })),
    h("div", { class: "row" }, btn));
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault(); btn.disabled = true;
    try {
      await api("/api/affiliate/payee/", { method: "PUT", body: { full_name: name.value.trim(), tax_id: tax.value.trim(), bank_name: bank.value.trim(), bank_account: account.value.trim(), account_holder: holder.value.trim(), declared: declared.checked } });
      toast("Đã lưu hồ sơ nhận tiền.");
    } catch (e) { toast(e.message, "error"); }
    btn.disabled = false;
  });
  return form;
}

async function viewAffiliate() {
  current = null;
  await page("Giới thiệu bạn bè", async () => {
    const [me, payee] = await Promise.all([api("/api/affiliate/me/"), api("/api/affiliate/payee/")]);
    if (!me.enabled && !me.code) return h("div", { class: "card" }, h("p", { text: "Chương trình giới thiệu chưa mở." }));
    const tile = (value, text) => h("div", { class: "value-tile" }, h("span", { class: "value", text: value }), h("span", { class: "label", text }));
    let share;
    if (me.code) {
      const copy = h("button", { class: "btn small primary", text: "Chép link", onclick: async () => {
        try { await navigator.clipboard.writeText(me.link); toast("Đã chép link."); } catch (e) { toast("Trình duyệt không cho chép, hãy bôi đen link để chép.", "error"); }
      } });
      share = h("div", { class: "card stack" }, h("h2", { text: "Mã của bạn" }), h("strong", { class: "plan-price mono", id: "ref-code", text: me.code }),
        h("p", { class: "small mono", id: "ref-link", text: me.link }), h("div", { class: "row" }, copy));
    } else {
      const btn = h("button", { class: "btn primary", id: "ref-get", text: "Lấy mã giới thiệu của tôi" });
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try { await api("/api/affiliate/me/", { method: "POST" }); viewAffiliate(); }
        catch (e) { toast(e.message, "error"); btn.disabled = false; }
      });
      share = h("div", { class: "card stack" }, h("h2", { text: "Bắt đầu giới thiệu" }), h("div", { class: "row" }, btn));
    }
    return h("div", { class: "stack" },
      h("div", { class: "card" }, h("p", { class: "small", text: affiliateRule(me) })),
      me.enabled ? null : h("div", { class: "banner warn small", text: "Chương trình đang tạm ngừng nhận người mới." }),
      share,
      h("div", { class: "value-grid" }, tile(fmtNum(me.invited), "Người đã đăng ký"), tile(fmtNum(me.bought), "Đã mua gói"), tile(fmtVnd(me.pending_vnd), "Đang chờ chi"), tile(fmtVnd(me.paid_vnd), "Đã chi")),
      h("p", { class: "muted small", text: (me.next_payout_on ? "Ngày chi kế tiếp: " + new Date(me.next_payout_on).toLocaleDateString("vi-VN") + ". " : "") + (me.last_paid_at ? "Lần chi gần nhất: " + new Date(me.last_paid_at).toLocaleDateString("vi-VN") + "." : "") }),
      payeeForm(payee));
  });
}
