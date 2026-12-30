/* Trợ lý Zalo AI admin UI — "Gói và thanh toán": current plan, usage, side-by-side comparison,
 * upgrade buttons and payment history. Reuses loadPlans/planCard (public.js) and the OnePay
 * checkout in account.js. Classic script (no build step): top-level names are shared. */
"use strict";

const PLAN_ORDER = ["basic", "pro", "enterprise"];
const planCell = (v) => (v === true ? "✓" : v === false ? "—" : v === null ? "Không giới hạn" : fmtNum(v));
// Rows of the comparison table, read from the price list the server sends.
// Free trial: what is left of it, or the offer to start it. `billing` = /api/billing/status/.
const trialEnd = (t) => new Date(t.ends_at).toLocaleDateString("vi-VN");
const TRIAL_PROMISE = "Không cần thẻ, không tự trừ tiền. Hết hạn tài khoản tự về gói Base miễn phí, dữ liệu được giữ nguyên.";
function trialBanner(billing) {
  const t = billing && billing.trial;
  if (!t || !t.active) return null;
  return h("a", { class: "banner " + (t.days_left <= 3 ? "warn" : "info"), href: "#/plan", id: "trial-banner" },
    h("strong", { text: "Đang dùng thử gói " + t.tier_name + ": " }),
    h("span", { class: "grow", text: "còn " + t.days_left + " ngày, đến " + trialEnd(t) + ". Hết hạn tự về gói Base, không trừ tiền. Xem gói →" }));
}
// Free plan with a time limit (billing.free_period, only on Base and only when a limit applies).
const freeEnd = (f) => new Date(f.ends_at).toLocaleDateString("vi-VN");
function freeBanner(billing) {
  const f = billing && billing.free_period;
  if (!f || (!f.ended && f.days_left > 7)) return null;
  return h("a", { class: "banner " + (f.ended ? "danger" : "warn"), href: "#/plan", id: "free-banner" },
    h("strong", { text: f.ended ? "Đã hết thời gian dùng miễn phí: " : "Sắp hết thời gian dùng miễn phí: " }),
    h("span", { class: "grow", text: f.ended
      ? "AI đang tạm dừng tự trả lời. Bạn vẫn trả lời được bằng tay. Mua gói →"
      : "còn " + f.days_left + " ngày, đến " + freeEnd(f) + ". Xem gói →" }));
}
function freeCard(billing) {
  const f = billing && billing.free_period;
  if (!f) return null;
  return h("div", { class: "card stack", id: "free-card" },
    h("h2", { text: f.ended ? "Đã hết thời gian dùng miễn phí" : "Thời gian dùng miễn phí" }),
    h("p", { text: f.ended
      ? "Hết hạn từ ngày " + freeEnd(f) + ". AI đang tạm dừng tự trả lời."
      : "Còn " + f.days_left + " ngày, đến hết ngày " + freeEnd(f) + "." }),
    h("p", { class: "muted small", text: "Bạn vẫn đăng nhập, trả lời khách bằng tay và giữ nguyên dữ liệu. Mua gói là AI tự trả lời tiếp ngay." }));
}

function trialCard(billing, after) {
  const t = billing && billing.trial;
  if (!t || (!t.active && !t.available) || (!t.active && !can("owner"))) return null;
  if (t.active) return h("div", { class: "card stack", id: "trial-card" },
    h("h2", { text: "Bạn đang dùng thử gói " + t.tier_name }),
    h("p", {}, "Còn ", h("strong", { text: t.days_left + " ngày" }), ", đến hết ngày " + trialEnd(t) + "."),
    h("p", { class: "muted small", text: TRIAL_PROMISE + " Mua gói trong lúc dùng thử thì những ngày còn lại được cộng thêm (gói cao hơn thì quy đổi theo giá)." }));
  const btn = h("button", { class: "btn primary", id: "trial-start", text: "Dùng thử " + t.tier_name + " " + t.days + " ngày miễn phí" });
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try { await api("/api/billing/trial/", { method: "POST" }); toast("Đã bật dùng thử gói " + t.tier_name + "."); await loadQuota(true); if (location.hash.startsWith("#/plan")) after(); }
    catch (e) { toast(e.message, "error"); btn.disabled = false; }
  });
  return h("div", { class: "card stack", id: "trial-card" }, h("h2", { text: "Dùng thử trước, trả phí sau" }),
    h("p", { text: "Dùng đủ tính năng gói " + t.tier_name + " trong " + t.days + " ngày rồi mới quyết định." }),
    h("p", { class: "muted small", text: TRIAL_PROMISE }), h("div", { class: "row" }, btn));
}

const planCompareRows = (plans) => [
  ["Kênh Zalo", (p) => p.limits.max_channels],
  ["Người dùng (nhân viên)", (p) => p.limits.max_users],
  ["Liên hệ", (p) => p.limits.max_contacts],
  ["Lượt AI mỗi tháng", (p) => p.limits.max_ai_turns_month],
  ["Nhóm Zalo bật trợ lý", (p) => (p.compare ? p.compare.max_groups : undefined)],
  ["Xuất báo cáo CSV", (p) => (p.compare ? p.compare.analytics_export : undefined)],
].filter(([, get]) => plans.every((p) => get(p) !== undefined));

// "Lượt AI tháng này": included quota, not an extra charge — stays consistent with
// #plan-is-all-you-pay below (UI review 23/12, "hai cách tính tiền"): hết lượt chỉ tạm dừng
// AI tới tháng sau hoặc khi nâng gói, không bị trừ thêm tiền.
function aiTurnsCard(billing) {
  const t = billing && billing.ai_turns;
  if (!t || t.limit === null) return null;
  const pct = Math.min(100, Math.round((t.used / Math.max(1, t.limit)) * 100));
  const fill = h("div", { class: "fill" + (t.over ? " warn" : "") });
  fill.style.width = pct + "%";
  return h("div", { class: "card stack", id: "ai-turns-card" },
    h("h2", { text: "Lượt AI tháng này" }),
    h("div", { class: "bars" }, h("div", { class: "bar-row" }, h("span", { class: "ellipsis", text: "Đã dùng" }), h("div", { class: "track" }, fill), h("span", { class: "num", text: fmtNum(t.used) + "/" + fmtNum(t.limit) }))),
    t.over
      ? h("p", { class: "small warn-text", text: "Đã dùng hết lượt AI của gói tháng này. AI tạm dừng tự trả lời tới kỳ sau; bạn vẫn trả lời được bằng tay, hoặc nâng gói để AI tiếp tục ngay." })
      : h("p", { class: "muted small", text: "Lượt AI nằm trong gói, không tính thêm tiền. Hết lượt thì AI tạm dừng tới tháng sau hoặc khi bạn nâng gói." }));
}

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
    const online = !!billing.online_payment || !!billing.sepay_online_payment;
    const owner = can("owner");
    const onTrial = !!(billing.trial && billing.trial.active);
    // A trial is not a bought plan: the plan being tried is still something to buy.
    const myIdx = onTrial ? 0 : PLAN_ORDER.indexOf(plan.tier);
    const mine = catalog.plans.find((p) => p.code === plan.tier);
    const cards = catalog.plans.map((p) => {
      const idx = PLAN_ORDER.indexOf(p.code);
      // The server says what may be bought (services.buy_state); the fallback is for an old reply.
      const offer = (billing.offers || {})[p.code] || { state: idx > myIdx ? "buy" : "", carried_days: 0 };
      let action = null;
      if (offer.state === "buy" && owner) {
        if (online) action = h("a", { class: "btn block primary", href: "#/checkout/" + p.code, text: (onTrial && p.code === plan.tier ? "Mua gói " : "Nâng cấp lên ") + p.name });
        else {
          const requested = plan.requested_tier === p.code;
          action = h("button", { class: "btn block" + (requested ? "" : " primary"), text: requested ? "Đã gửi yêu cầu, gửi lại" : (onTrial && p.code === plan.tier ? "Đăng ký mua gói " : "Yêu cầu nâng cấp lên ") + p.name });
          action.addEventListener("click", async () => {
            action.disabled = true;
            try { const r = await api("/api/plan/upgrade-request/", { method: "POST", body: { tier: p.code } }); toast(r.detail); viewPlan(); }
            catch (e) { toast(e.message, "error"); action.disabled = false; }
          });
        }
      } else if (offer.state === "renew" && owner && online) {
        action = h("a", { class: "btn block", href: "#/checkout/" + p.code, text: "Gia hạn" });
      }
      if (action && offer.carried_days > 0) action = h("div", { class: "stack-tight" }, action,
        h("p", { class: "small muted", text: "Được cộng thêm " + offer.carried_days + " ngày từ gói đang dùng." }));
      return planCard(p, { badge: p.code === plan.tier ? (onTrial ? "Đang dùng thử" : "Gói hiện tại") : p.code === "pro" ? "Phổ biến" : null, badgeKind: p.code === plan.tier ? "ok" : "info", action });
    });
    const usage = state.quota ? quotaCard(state.quota) : null;
    return h("div", { class: "stack" },
      h("div", { class: "card stack", id: "plan-current" },
        h("h2", { text: "Gói của bạn" }),
        h("div", { class: "row" }, h("strong", { class: "plan-name", text: TIER_NAME[plan.tier] || plan.tier }),
          billing.free_period && billing.free_period.ended ? chip("Hết hạn miễn phí", "danger") : billing.trial && billing.trial.active ? chip("Đang dùng thử miễn phí", "ok") : chip(mine ? (mine.price_vnd ? mine.price_label : "Miễn phí") : "", plan.tier === "basic" ? "" : "ok"),
          plan.requested_tier
            ? chip((online ? "Bạn đã chọn gói " : "Đã yêu cầu nâng cấp: ") + (TIER_NAME[plan.requested_tier] || plan.requested_tier), "warn")
            : null),
        billing.gift && billing.gift.active ? h("p", { class: "small", id: "plan-gift" }, chip("Gói được tặng", "info"), " " + (billing.gift.ends_at ? "Dùng đến hết ngày " + new Date(billing.gift.ends_at).toLocaleDateString("vi-VN") + "." : "Không thời hạn.")) : null,
        billing.paid_until && !(billing.gift && billing.gift.active) ? h("p", { class: "small" }, h("span", { class: "muted", text: "Có hiệu lực đến: " }), h("strong", { text: new Date(billing.paid_until).toLocaleDateString("vi-VN") })) : null,
        // Said once, plainly: the plan is the whole bill. Cost per AI call is the platform's
        // own supplier cost and is not charged on (UI review 23/12, "hai cách tính tiền").
        h("p", { class: "small", id: "plan-is-all-you-pay", text: "Giá gói là toàn bộ số tiền bạn trả hằng tháng. Không tính thêm theo số tin nhắn, số lượt AI trả lời hay số lượt dùng kỹ năng." }),
        owner ? null : h("p", { class: "muted small", text: "Chỉ chủ tài khoản được nâng cấp hoặc thanh toán." })),
      freeCard(billing),
      trialCard(billing, viewPlan),
      aiTurnsCard(billing),
      usage,
      h("div", { class: "card stack" }, h("h2", { text: "So sánh các gói" }), planCompareTable(catalog.plans, plan.tier)),
      h("div", { class: "plan-grid", id: "plan-cards" }, cards),
      paymentNote(!!billing.online_payment, !!billing.sepay_online_payment, catalog.free_days),
      supportLine(catalog.support),
      !online && billing.reason && billing.reason.indexOf("chạy thử") >= 0 ? h("p", { class: "muted small", text: billing.reason }) : null,
      orders.results.length ? h("div", { class: "card stack" }, h("h2", { text: "Lịch sử thanh toán" }), paymentTable(orders.results)) : h("div", { class: "card flat muted small", text: can("admin") ? "Chưa có giao dịch thanh toán nào." : "Lịch sử thanh toán chỉ hiện cho quản trị viên." }));
  });
}
