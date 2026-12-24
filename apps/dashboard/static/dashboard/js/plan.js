/* Trợ lý Zalo AI admin UI — "Gói và thanh toán": current plan, usage, side-by-side comparison,
 * upgrade buttons and payment history. Reuses loadPlans/planCard (public.js) and the OnePay
 * checkout in account.js. Classic script (no build step): top-level names are shared. */
"use strict";

const PLAN_ORDER = ["basic", "pro", "enterprise"];
const planCell = (v) => (v === true ? "✓" : v === false ? "—" : v === null ? "Không giới hạn" : fmtNum(v));
// Rows of the comparison table, read from the price list the server sends.
const planCompareRows = (plans) => [
  ["Kênh Zalo", (p) => p.limits.max_channels],
  ["Người dùng (nhân viên)", (p) => p.limits.max_users],
  ["Liên hệ", (p) => p.limits.max_contacts],
  ["Nhóm Zalo bật trợ lý", (p) => (p.compare ? p.compare.max_groups : undefined)],
  ["Xuất báo cáo CSV", (p) => (p.compare ? p.compare.analytics_export : undefined)],
].filter(([, get]) => plans.every((p) => get(p) !== undefined));

function planCompareTable(plans, myTier) {
  const rows = planCompareRows(plans);
  return h("div", { class: "table-wrap" }, h("table", { class: "simple plan-compare" },
    h("thead", {}, h("tr", {}, h("th", { text: "Tính năng" }), plans.map((p) => h("th", { class: p.code === myTier ? "current" : "", text: p.name + (p.code === myTier ? " (hiện tại)" : "") })))),
    h("tbody", {}, rows.map(([name, get]) => h("tr", {}, h("td", { text: name }), plans.map((p) => h("td", { class: p.code === myTier ? "current" : "", text: planCell(get(p)) })))),
      h("tr", {}, h("td", { text: "Giá" }), plans.map((p) => h("td", { class: p.code === myTier ? "current" : "", text: p.price_vnd ? p.price_label : "Miễn phí" }))))));
}

async function viewPlan() {
  current = null;
  await page("Gói và thanh toán", async () => {
    const [plan, catalog, billing, orders, quota] = await Promise.all([
      api("/api/plan/"),
      loadPlans().catch(() => ({ plans: [] })),
      api("/api/billing/status/").catch(() => ({ online_payment: false })),
      can("admin") ? api("/api/billing/orders/").catch(() => ({ results: [] })) : Promise.resolve({ results: [] }),
      api("/api/ops/quota/").catch(() => null),
    ]);
    if (quota) state.quota = quota;
    const online = !!billing.online_payment;
    const owner = can("owner");
    const myIdx = PLAN_ORDER.indexOf(plan.tier);
    const mine = catalog.plans.find((p) => p.code === plan.tier);
    const cards = catalog.plans.map((p) => {
      const idx = PLAN_ORDER.indexOf(p.code);
      let action = null;
      if (idx > myIdx && owner) {
        if (online) action = h("a", { class: "btn block primary", href: "#/checkout/" + p.code, text: "Nâng cấp lên " + p.name });
        else {
          const requested = plan.requested_tier === p.code;
          action = h("button", { class: "btn block" + (requested ? "" : " primary"), text: requested ? "Đã gửi yêu cầu, gửi lại" : "Yêu cầu nâng cấp lên " + p.name });
          action.addEventListener("click", async () => {
            action.disabled = true;
            try { const r = await api("/api/plan/upgrade-request/", { method: "POST", body: { tier: p.code } }); toast(r.detail); viewPlan(); }
            catch (e) { toast(e.message, "error"); action.disabled = false; }
          });
        }
      } else if (idx === myIdx && idx > 0 && owner && online) {
        action = h("a", { class: "btn block", href: "#/checkout/" + p.code, text: "Gia hạn" });
      }
      return planCard(p, { badge: p.code === plan.tier ? "Gói hiện tại" : p.code === "pro" ? "Phổ biến" : null, badgeKind: p.code === plan.tier ? "ok" : "info", action });
    });
    const usage = state.quota ? quotaCard(state.quota) : null;
    return h("div", { class: "stack" },
      h("div", { class: "card stack", id: "plan-current" },
        h("h2", { text: "Gói của bạn" }),
        h("div", { class: "row" }, h("strong", { class: "plan-name", text: TIER_NAME[plan.tier] || plan.tier }),
          chip(mine ? (mine.price_vnd ? mine.price_label : "Miễn phí") : "", plan.tier === "basic" ? "" : "ok"),
          plan.requested_tier && !online ? chip("Đã yêu cầu nâng cấp: " + (TIER_NAME[plan.requested_tier] || plan.requested_tier), "warn") : null),
        billing.paid_until ? h("p", { class: "small" }, h("span", { class: "muted", text: "Có hiệu lực đến: " }), h("strong", { text: new Date(billing.paid_until).toLocaleDateString("vi-VN") })) : null,
        // Said once, plainly: the plan is the whole bill. Cost per AI call is the platform's
        // own supplier cost and is not charged on (UI review 23/12, "hai cách tính tiền").
        h("p", { class: "small", id: "plan-is-all-you-pay", text: "Giá gói là toàn bộ số tiền bạn trả hằng tháng. Không tính thêm theo số tin nhắn, số lượt AI trả lời hay số lượt dùng kỹ năng." }),
        owner ? null : h("p", { class: "muted small", text: "Chỉ chủ tài khoản được nâng cấp hoặc thanh toán." })),
      usage,
      h("div", { class: "card stack" }, h("h2", { text: "So sánh các gói" }), planCompareTable(catalog.plans, plan.tier)),
      h("div", { class: "plan-grid", id: "plan-cards" }, cards),
      paymentNote(online),
      !online && billing.reason && billing.reason.indexOf("chạy thử") >= 0 ? h("p", { class: "muted small", text: billing.reason }) : null,
      orders.results.length ? h("div", { class: "card stack" }, h("h2", { text: "Lịch sử thanh toán" }), paymentTable(orders.results)) : h("div", { class: "card flat muted small", text: can("admin") ? "Chưa có giao dịch thanh toán nào." : "Lịch sử thanh toán chỉ hiện cho quản trị viên." }));
  });
}
