/* Quản trị nền tảng › Thu tiền: trial length and the referral switch, gifts, manual payments,
 * the revenue ledger and referral payouts. Classic script (no build step). */
"use strict";

const dmy = (iso) => (iso ? new Date(iso).toLocaleDateString("vi-VN") : "—");

// A small form in a dialog; resolves to the form's values, or null when cancelled.
function askForm(title, fields, okText) {
  return openDialog((close) => {
    const cancel = h("button", { type: "button", class: "btn ghost", text: "Hủy", onclick: () => close(null) });
    const form = h("form", { class: "stack" }, dialogText(title), fields.map(([, label, control]) => field(label, control)),
      h("div", { class: "row dialog-actions" }, cancel, h("button", { type: "submit", class: "btn primary", text: okText })));
    form.addEventListener("submit", (e) => { e.preventDefault(); close(Object.fromEntries(fields.map(([key, , control]) => [key, control.value.trim()]))); });
    return { body: form, focus: fields[0][2] };
  });
}
const tierSelect = (id) => select(id, { pro: "Pro", enterprise: "Enterprise" }, "pro");
const textInput = (id, attrs) => h("input", { id, type: "text", maxlength: "500", required: true, ...(attrs || {}) });
async function operatorPost(path, body, done, method) {
  try { await api(path, { method: method || "POST", body }); toast(done); return true; }
  catch (e) { toast(e.message, "error"); return false; }
}

// Buttons on one customer's row in the "Khách hàng" list.
function operatorMoneyButtons(t, after) {
  const base = `/api/operator/tenants/${t.id}/`;
  const give = async () => {
    const data = await askForm(`Tặng gói cho “${t.name}”\n\nKhông tặng đè lên gói khách đang trả tiền. Cũng dùng để cấp thêm ngày dùng thử.`, [
      ["tier", "Gói", tierSelect("gift_tier")],
      ["ends_on", "Dùng đến hết ngày (để trống = không thời hạn)", h("input", { id: "gift_ends", type: "date" })],
      ["reason", "Lý do", textInput("gift_reason")],
    ], "Tặng gói");
    if (data && await operatorPost(base + "grant/", { ...data, ends_on: data.ends_on || null }, "Đã tặng gói.")) after();
  };
  const record = async () => {
    const data = await askForm(`Ghi thu tiền của “${t.name}”\n\nDùng khi đã nhận tiền ngoài cổng thanh toán. Gói được bật ngay.`, [
      ["tier", "Gói", tierSelect("pay_tier")],
      ["months", "Số tháng", h("input", { id: "pay_months", type: "number", min: "1", max: "36", value: "1", required: true })],
      ["amount_vnd", "Số tiền đã nhận (đ)", h("input", { id: "pay_amount", type: "number", min: "1", required: true })],
      ["note", "Ghi chú (số giao dịch, người chuyển)", textInput("pay_note")],
    ], "Ghi thu");
    if (data && await operatorPost(base + "payments/", data, "Đã ghi thu và bật gói.")) after();
  };
  const revoke = async () => {
    if (!await askConfirm(`Thu hồi gói tặng của “${t.name}”?\n\nKhách về gói Base ngay.`)) return;
    if (await operatorPost(base + "grant/", undefined, "Đã thu hồi.", "DELETE")) after();
  };
  return h("div", { class: "row" },
    h("button", { class: "btn small ghost", text: "Tặng gói", "aria-label": "Tặng gói cho " + t.name, onclick: give }),
    h("button", { class: "btn small ghost", text: "Ghi thu tiền", "aria-label": "Ghi thu tiền của " + t.name, onclick: record }),
    t.gift ? h("button", { class: "btn small ghost", text: "Thu hồi gói tặng", onclick: revoke }) : null);
}
const giftChip = (t) => (t.gift ? h("div", {}, chip("Được tặng " + (t.gift.ends_at ? "đến " + dmy(t.gift.ends_at) : "không thời hạn"), "info", { title: t.gift.reason })) : null);

// "Xác nhận đã trả" on a waiting / failed order.
function confirmOrderButton(o, after) {
  if (o.status === "paid") return null;
  return h("button", { class: "btn small ghost", text: "Xác nhận đã trả", "aria-label": "Xác nhận đã trả đơn " + o.order_code, onclick: async () => {
    const data = await askForm(`Xác nhận đã nhận tiền cho đơn ${o.order_code}\n\nGói ${TIER_NAME[o.tier] || o.tier} của “${o.tenant_name}” được bật ngay.`, [
      ["amount_vnd", "Số tiền thực nhận (đ)", h("input", { id: "cf_amount", type: "number", min: "1", value: String(o.amount_vnd), required: true })],
      ["note", "Ghi chú", textInput("cf_note")],
    ], "Xác nhận đã trả");
    if (data && await operatorPost(`/api/operator/payments/${o.order_code}/confirm/`, data, "Đã xác nhận.")) after();
  } });
}

const table = (heads, rows, emptyText) => (rows.length
  ? h("div", { class: "table-wrap" }, h("table", { class: "data-table stack-table" },
      h("thead", {}, h("tr", {}, heads.map((t) => h("th", { text: t })))),
      h("tbody", {}, rows.map((cells) => h("tr", {}, cells.map((c, i) => h("td", { "data-label": heads[i] }, c)))))))
  : empty(emptyText));
const csvButton = (url, name) => h("button", { class: "btn small ghost", text: "⬇ Xuất CSV", onclick: async () => {
  try { await downloadFile(url, name); } catch (e) { toast(e.message, "error"); }
} });

function platformCard(cfg, after) {
  const days = h("input", { id: "cfg_trial_days", type: "number", min: "0", max: "365", value: String(cfg.trial_days), required: true });
  const form = h("form", { class: "row" }, field("Số ngày dùng thử cho khách mới (0 = tắt)", days), h("button", { class: "btn primary", type: "submit", text: "Lưu" }));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (await operatorPost("/api/operator/settings/", { trial_days: Number(days.value) }, "Đã lưu số ngày dùng thử.", "PATCH")) after();
  });
  const on = cfg.affiliate_enabled;
  const toggle = h("button", { class: "btn small" + (on ? " ghost" : " primary"), id: "cfg_affiliate", text: on ? "Tắt chương trình giới thiệu" : "Bật chương trình giới thiệu" });
  toggle.addEventListener("click", async () => {
    const question = on
      ? "Tắt chương trình giới thiệu?\n\nKhông nhận người mới. Khách đã được giới thiệu vẫn sinh hoa hồng đến hết thời hạn."
      : "Bật chương trình giới thiệu cho khách thật?\n\nBạn xác nhận với tư cách chủ ứng dụng: mọi người dùng được lấy mã giới thiệu, và nền tảng trả hoa hồng thật theo chính sách đang cấu hình.";
    if (!await askConfirm(question, { okText: on ? "Tắt" : "Tôi xác nhận, bật", danger: false })) return;
    if (await operatorPost("/api/operator/settings/", { affiliate_enabled: !on }, on ? "Đã tắt." : "Đã bật.", "PATCH")) { affiliateTermsCache = null; after(); }
  });
  return h("div", { class: "card stack", id: "op-platform" }, h("h2", { text: "Dùng thử và giới thiệu" }), form,
    h("div", { class: "row" }, chip(on ? "Giới thiệu: đang bật" : "Giới thiệu: đang tắt", on ? "ok" : ""), toggle));
}

function revenueCard(data, after) {
  const sm = data.summary;
  const rows = data.results.map((e) => [
    dmy(e.at), e.tenant_name,
    e.kind_label + " · " + (TIER_NAME[e.tier] || e.tier) + (e.months ? " · " + e.months + " tháng" : ""),
    fmtVnd(e.amount_vnd),
    h("span", { class: "small", text: e.method + (e.actor ? " · " + e.actor : "") + (e.note ? " · " + e.note : "") }),
    e.refunded_at ? chip("Đã hoàn " + dmy(e.refunded_at), "warn") : e.kind === "gift" ? "—" : h("button", { class: "btn small ghost", text: "Ghi hoàn tiền", onclick: async () => {
      const reason = await askText("Ghi hoàn tiền khoản " + fmtVnd(e.amount_vnd) + " của " + e.tenant_name + "\n\nKhoản này không còn tính vào doanh thu, hoa hồng chưa chi bị hủy. Gói của khách giữ nguyên, cần thì đổi ở mục Khách hàng. Lý do:");
      if (reason && reason.trim() && await operatorPost(`/api/operator/revenue/${e.id}/refund/`, { reason: reason.trim() }, "Đã ghi hoàn tiền.")) after();
    } }),
  ]);
  return h("div", { class: "card stack", id: "op-revenue" },
    h("div", { class: "row spread" }, h("h2", { text: "Sổ doanh thu" }), csvButton("/api/operator/revenue/export/", "so-doanh-thu.csv")),
    h("p", { class: "muted small", text: "Tiền thật đã thu: " + fmtVnd(sm.total_vnd) + " · " + fmtNum(sm.paid) + " lượt thu · " + fmtNum(sm.gifts) + " lượt tặng (0đ, không tính doanh thu). Hiển thị " + data.results.length + "/" + data.count + "." }),
    table(["Ngày", "Khách", "Nội dung", "Số tiền", "Cách ghi", "Hoàn tiền"], rows, "Chưa có khoản nào."));
}

const COMMISSION_STATUS = { due: "Đến hạn chi", waiting: "Chờ chi", paid: "Đã chi", void: "Đã hủy" };
function commissionCard() {
  const filter = select("op_com_status", COMMISSION_STATUS, "due", { "aria-label": "Lọc hoa hồng" });
  const body = h("div", { class: "stack" });
  const load = async () => {
    const status = filter.value;
    let data;
    try { data = await api("/api/operator/commissions/?page_size=200&status=" + status); }
    catch (e) { body.replaceChildren(errorBox(e)); return; }
    if (status !== filter.value) return;
    const rows = data.results.map((c) => [
      h("div", {}, h("strong", { text: c.referrer }), h("div", { class: "muted small", text: [c.referrer_email, c.referrer_phone].filter(Boolean).join(" · ") })),
      c.payee ? h("div", { class: "small" }, h("div", { text: c.payee.bank_name + " · " + c.payee.bank_account }), h("div", { text: c.payee.account_holder }), h("div", { class: "muted", text: "CCCD/MST " + c.payee.tax_id })) : chip("Chưa có hồ sơ", "warn"),
      c.customer,
      h("div", {}, h("strong", { text: fmtVnd(c.amount_vnd) }), h("div", { class: "muted small", text: c.rate_percent + "% của " + fmtVnd(c.base_vnd) })),
      dmy(c.payout_on),
      status === "paid" ? dmy(c.paid_at) : status === "void" ? c.void_reason : h("div", { class: "row" },
        c.payable ? h("button", { class: "btn small primary", text: "Đã chi", onclick: async () => {
          if (!await askConfirm(`Xác nhận đã chuyển ${fmtVnd(c.amount_vnd)} cho ${c.referrer}?`, { okText: "Đã chi" })) return;
          if (await operatorPost(`/api/operator/commissions/${c.id}/pay/`, undefined, "Đã ghi là đã chi.")) load();
        } }) : h("span", { class: "muted small", text: "Đang trong thời gian chờ" }),
        h("button", { class: "btn small ghost", text: "Hủy khoản", onclick: async () => {
          const reason = await askText("Hủy khoản hoa hồng này\n\nLý do:");
          if (reason && reason.trim() && await operatorPost(`/api/operator/commissions/${c.id}/void/`, { reason: reason.trim() }, "Đã hủy.")) load();
        } })),
    ]);
    const t = data.totals;
    body.replaceChildren(
      h("p", { class: "muted small", text: "Đến hạn " + fmtVnd(t.due) + " · Chờ " + fmtVnd(t.waiting) + " · Đã chi " + fmtVnd(t.paid) + " · Đã hủy " + fmtVnd(t.void) }),
      table(["Người giới thiệu", "Nhận tiền", "Khách", "Hoa hồng", "Ngày chi", "Thao tác"], rows, "Không có khoản nào."));
  };
  filter.addEventListener("change", load);
  load();
  return h("div", { class: "card stack", id: "op-commissions" },
    h("div", { class: "row spread" }, h("h2", { text: "Hoa hồng giới thiệu" }), csvButton("/api/operator/commissions/export/", "hoa-hong.csv")),
    filter, body);
}

async function viewOperatorMoney() {
  current = null;
  await page("Quản trị nền tảng", async () => {
    const [cfg, revenue] = await Promise.all([api("/api/operator/settings/"), api("/api/operator/revenue/?page_size=100")]);
    return h("div", { class: "stack" }, operatorTabs("money"), platformCard(cfg, viewOperatorMoney), revenueCard(revenue, viewOperatorMoney), commissionCard());
  });
}
