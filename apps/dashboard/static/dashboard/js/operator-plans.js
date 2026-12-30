/* Trợ lý Zalo AI admin UI — Operator Console, tab "Bảng giá": what each plan costs and gives,
 * and how long the free plan lasts. One source for the price page, checkout and plan limits
 * (common/limits.py). Classic script (no build step): top-level names are shared. */
"use strict";

const PLAN_LIMIT_FIELDS = [
  ["max_channels", "Kênh Zalo", false],
  ["max_users", "Người dùng (nhân viên)", false],
  ["max_contacts", "Liên hệ", false],
  ["max_ai_turns_month", "Lượt AI mỗi tháng (trống = không giới hạn)", true],
  ["max_groups", "Nhóm Zalo bật trợ lý (trống = không giới hạn)", true],
];

const numberInput = (id, value, attrs) => h("input", { id, type: "number", min: "0", step: "1", inputmode: "numeric", value: value === null || value === undefined ? "" : String(value), ...(attrs || {}) });
const numberOrNull = (input) => (input.value.trim() === "" ? null : Number(input.value));

function planSummary(tier, freeDays) {
  if (!tier.paid) return "0đ" + (freeDays ? ", miễn phí " + freeDays + " ngày" : ", không giới hạn thời gian");
  const year = (tier.period_prices || {})["12"];
  return fmtVnd(tier.price_vnd) + "/tháng" + (year ? ", " + fmtVnd(year) + "/12 tháng" : "");
}

function planEditor(tier, data, after) {
  const id = (name) => "plan_" + tier.code + "_" + name;
  const fields = [];
  const prices = {};
  let monthly = null;
  if (tier.paid) {
    monthly = numberInput(id("price_vnd"), tier.price_vnd, { min: "1000", required: true });
    fields.push(field("Giá 1 tháng (đ)", monthly));
    data.month_options.filter((m) => m !== 1).forEach((m) => {
      prices[m] = numberInput(id("price_" + m), (tier.period_prices || {})[String(m)], { min: "1000", placeholder: "trống = " + m + " × giá tháng" });
      fields.push(field("Giá " + m + " tháng (đ)", prices[m]));
    });
  }
  const limits = {};
  PLAN_LIMIT_FIELDS.forEach(([key, label, optional]) => {
    limits[key] = numberInput(id(key), tier[key], optional ? {} : { min: "1", required: true });
    fields.push(field(label, limits[key]));
  });
  const tagline = h("input", { id: id("tagline"), type: "text", maxlength: "200", value: tier.tagline });
  const lines = h("textarea", { id: id("features"), rows: "4" });
  lines.value = (tier.features || []).join("\n");
  const save = h("button", { class: "btn primary", type: "submit", text: "Lưu gói " + tier.name });
  const form = h("form", { class: "stack" },
    h("div", { class: "form-cols" }, fields),
    field("Câu giới thiệu trên trang giá", tagline),
    field("Quyền lợi ghi thêm trên trang giá (mỗi dòng một ý)", lines),
    h("p", { class: "muted small", text: "Số kênh, người dùng, liên hệ và nhóm tự hiện trên trang giá theo các ô bên trên, không cần gõ lại ở đây." }),
    h("div", { class: "row" }, save));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = { tagline: tagline.value.trim(), features: lines.value.split("\n").map((s) => s.trim()).filter(Boolean) };
    PLAN_LIMIT_FIELDS.forEach(([key]) => { body[key] = numberOrNull(limits[key]); });
    if (tier.paid) {
      body.price_vnd = Number(monthly.value);
      body.period_prices = Object.fromEntries(Object.entries(prices).map(([m, input]) => [m, numberOrNull(input)]));
    }
    const money = tier.paid && body.price_vnd !== tier.price_vnd ? `\n\nGiá 1 tháng: ${fmtVnd(tier.price_vnd)} → ${fmtVnd(body.price_vnd)}.` : "";
    const who = tier.paid ? "Khách đang trong kỳ đã trả giữ giá và quyền lợi cũ đến hết kỳ." : "Khách đang dùng gói miễn phí nhận hạn mức mới ngay.";
    if (!await askConfirm(`Lưu thay đổi gói ${tier.name}?${money}\n\nTrang bảng giá đổi ngay. ${who}`, { okText: "Lưu", danger: false })) return;
    save.disabled = true;
    if (await operatorPost(`/api/operator/plans/${tier.code}/`, body, "Đã lưu gói " + tier.name + ".", "PATCH")) { plansCache = null; after(); }
    else save.disabled = false;
  });
  return h("details", { class: "card", id: "plan-edit-" + tier.code },
    h("summary", {}, h("strong", { text: tier.name }), h("span", { class: "muted", text: " · " + planSummary(tier, data.free_days) })),
    form);
}

function freePeriodCard(data, after) {
  const days = numberInput("cfg_free_days", data.free_days, { min: "1", max: "3650", placeholder: "trống = không giới hạn" });
  const whom = select("cfg_free_whom", { new: "Chỉ tài khoản đăng ký từ khi bật", all: "Cả tài khoản miễn phí đang dùng (đếm từ hôm nay)" }, data.free_for_existing ? "all" : "new");
  const form = h("form", { class: "stack" },
    h("div", { class: "form-cols" }, field("Số ngày dùng miễn phí (30 = một tháng)", days), field("Áp dụng cho", whom)),
    h("p", { class: "muted small", text: "Tính từ ngày đăng ký, gồm cả những ngày dùng thử. Hết hạn thì AI tạm dừng tự trả lời; khách vẫn đăng nhập, trả lời bằng tay và giữ nguyên dữ liệu. Mua gói là AI chạy lại ngay." }),
    h("div", { class: "row" }, h("button", { class: "btn primary", type: "submit", text: "Lưu thời hạn miễn phí" })));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = { free_days: numberOrNull(days), free_for_existing: whom.value === "all" };
    const text = body.free_days
      ? `Giới hạn gói miễn phí còn ${body.free_days} ngày?\n\n` + (body.free_for_existing
        ? "Áp dụng cho khách mới và cả khách miễn phí đang dùng (đếm từ hôm nay)."
        : "Chỉ áp dụng cho tài khoản đăng ký từ khi bật. Khách đang dùng không bị ảnh hưởng.")
      : "Bỏ thời hạn gói miễn phí?\n\nMọi khách miễn phí dùng tiếp không giới hạn.";
    if (!await askConfirm(text, { okText: "Lưu", danger: false })) return;
    try {
      try { await api("/api/operator/settings/", { method: "PATCH", body }); }
      catch (err) {
        if (!(err.data && err.data.code === "confirm_pause")) throw err;
        if (!await askConfirm(err.data.detail + "\n\nVẫn lưu?", { okText: "Vẫn lưu", danger: true })) return;
        await api("/api/operator/settings/", { method: "PATCH", body: { ...body, confirm_pause: true } });
      }
      toast("Đã lưu thời hạn miễn phí.");
      plansCache = null;
      after();
    } catch (err) { toast(err.message, "error"); }
  });
  return h("div", { class: "card stack", id: "op-free-period" }, h("h2", { text: "Thời hạn gói miễn phí" }), form);
}

async function viewOperatorPlans() {
  current = null;
  await page("Quản trị nền tảng", async () => {
    const data = await api("/api/operator/plans/");
    return h("div", { class: "stack" },
      operatorTabs("plans"),
      h("div", { class: "banner info small" }, h("span", { class: "grow" }, "Giá tính bằng đồng, đã gồm VAT. Lưu xong là trang ", h("a", { href: "#/pricing", text: "bảng giá" }), " đổi ngay. Khách đang trong kỳ đã trả giữ giá và quyền lợi cũ đến hết kỳ.")),
      freePeriodCard(data, viewOperatorPlans),
      data.tiers.map((tier) => planEditor(tier, data, viewOperatorPlans)));
  });
}
