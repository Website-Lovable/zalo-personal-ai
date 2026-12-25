/* Trợ lý Zalo AI admin UI — Thống kê.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

// Analytics -------------------------------------------------------------------------
// A button for a feature the plan does not include. It stays clickable on purpose: a disabled
// button swallows the click and a phone has no hover, so the customer was told nothing at all.
function lockedFeatureButton(name, lock) {
  const label = "🔒 " + name;
  const btn = h("button", { class: "btn small ghost locked", id: "export-locked", "aria-label": label + ". " + lock.hint, text: label });
  btn.addEventListener("click", async () => {
    const up = await askConfirm(lock.hint + "\n\nXem các gói và nâng cấp?", { okText: "Xem các gói", cancelText: "Để sau", danger: false });
    if (up) location.hash = "#/plan";
  });
  return btn;
}

let analyticsDays = 7;
async function viewAnalytics() {
  current = null;
  await page("Thống kê", async () => {
    const data = await api("/api/dashboard/analytics/?days=" + analyticsDays);
    const tabs = h("div", { class: "tabs" }, [7, 30, 90].map((d) => h("button", { class: "btn small", "aria-pressed": String(analyticsDays === d), onclick: () => { analyticsDays = d; viewAnalytics(); }, text: d + " ngày" })));
    const sum = (arr) => arr.reduce((a, b) => a + b, 0);
    const totalIn = sum(data.messages.inbound), aiSent = sum(data.messages.ai_sent), approvedSent = sum(data.messages.approved_sent);
    const outcomes = Object.entries(data.ai_outcomes).filter(([, v]) => v > 0);
    const approvals = Object.entries(data.approvals).filter(([, v]) => v > 0);
    const hotTotal = data.hot_leads_total || 0;
    const convCreated = (data.conversations || {}).created || [];
    const hotLeadsSeries = (data.hot_leads || {}).hot_leads || [];
    await loadQuota();
    const lock = featureLock("analytics_export");
    const exportBtn = lock
      ? lockedFeatureButton("Xuất CSV", lock)
      : can("admin") ? h("button", { class: "btn small ghost", id: "export-csv", text: "⬇ Xuất CSV", onclick: async (ev) => {
          const btn = ev.currentTarget;
          btn.disabled = true;
          try { await downloadFile("/api/dashboard/analytics/export/?days=" + analyticsDays, "thong-ke-" + analyticsDays + "-ngay.csv"); toast("Đã tải file CSV."); }
          catch (e) { toast(e.message, "error"); }
          btn.disabled = false;
        } }) : null;
    const staffRows = (data.staff_stats || []).length
      ? h("table", { class: "data-table" },
          h("thead", {}, h("tr", {}, h("th", { text: "Nhân viên" }), h("th", { text: "Phụ trách" }), h("th", { text: "Đang xử lý" }), h("th", { text: "Đã lưu trữ" }), h("th", { text: "Lead nóng" }))),
          h("tbody", {}, ...(data.staff_stats || []).map((r) => h("tr", {},
            h("td", { text: r.username }), h("td", { text: fmtNum(r.total) }),
            h("td", { text: fmtNum(r.active) }), h("td", { text: fmtNum(r.archived) }), h("td", { text: fmtNum(r.hot) })))))
      : empty("Chưa có phân công.");
    const channelRows = (data.channel_stats || []).length
      ? h("table", { class: "data-table" },
          h("thead", {}, h("tr", {}, h("th", { text: "Kênh" }), h("th", { text: "Tin nhắn" }), h("th", { text: "Đến" }), h("th", { text: "AI gửi" }))),
          h("tbody", {}, ...(data.channel_stats || []).map((r) => h("tr", {},
            h("td", {}, h("span", { text: r.channel_name || "—" }), h("span", { class: "muted small", text: " (" + label("channel_type", r.channel_type) + ")" })),
            h("td", { text: fmtNum(r.messages) }), h("td", { text: fmtNum(r.inbound) }), h("td", { text: fmtNum(r.ai_sent) })))))
      : empty("Chưa có dữ liệu kênh.");
    return h("div", { class: "stack" }, h("div", { class: "row spread" }, tabs, exportBtn),
      h("div", { class: "kpis" },
        h("div", { class: "card kpi" }, h("div", { class: "value", text: fmtNum(totalIn) }), h("div", { class: "label", text: "Tin đến" })),
        h("div", { class: "card kpi" }, h("div", { class: "value", text: fmtNum(aiSent) }), h("div", { class: "label", text: "AI tự gửi" })),
        h("div", { class: "card kpi" }, h("div", { class: "value", text: fmtNum(approvedSent) }), h("div", { class: "label", text: "Gửi sau khi duyệt" })),
        h("div", { class: "card kpi" + (hotTotal > 0 ? " alert" : "") }, h("div", { class: "value", text: fmtNum(hotTotal) }), h("div", { class: "label", text: "Lead nóng" })),
        h("div", { class: "card kpi" }, h("div", { class: "value", text: data.approval_median_minutes === null ? "—" : data.approval_median_minutes + "′" }), h("div", { class: "label", text: "Thời gian duyệt (trung vị)" }))),
      h("div", { class: "grid-2" },
        h("div", { class: "card" }, h("h2", { text: "Tin nhắn theo ngày" }), messageChart(data)),
        h("div", { class: "card" }, h("h2", { text: "Xu hướng hội thoại & lead nóng" }),
          lineChart(data.days, [
            { name: "Hội thoại mới", color: "var(--primary)", values: convCreated },
            { name: "Lead nóng", color: "var(--alert, #e55)", values: hotLeadsSeries },
          ]))),
      h("div", { class: "grid-2" },
        h("div", { class: "card" }, h("h2", { text: "AI đã xử lý thế nào" }), outcomes.length ? bars(outcomes, (k) => label("outcome", k)) : empty("Chưa có dữ liệu."),
          h("p", { class: "muted small", text: "Độ tin cậy trung bình: " + (data.ai_avg_confidence === null ? "—" : Math.round(data.ai_avg_confidence * 100) + "%") })),
        h("div", { class: "card" }, h("h2", { text: "Hàng đợi duyệt" }), approvals.length ? bars(approvals, (k) => label("approval_status", k)) : empty("Chưa có dữ liệu."))),
      h("div", { class: "card" }, h("div", { class: "row spread" }, h("h2", { text: "Hiệu suất nhân viên" })), staffRows),
      h("div", { class: "card" }, h("h2", { text: "Chi tiết theo kênh" }), channelRows),
      h("div", { class: "grid-2" },
        h("div", { class: "card" }, h("h2", { text: "Theo loại kênh" }), Object.keys(data.messages_by_channel_type).length ? bars(Object.entries(data.messages_by_channel_type), (k) => label("channel_type", k)) : empty("Chưa có dữ liệu.")),
        // Đợt A: supplier name and token counts are for the people running the platform.
        // A renting customer sees how much the assistant worked, in plain words.
        isPlatformStaff()
          ? h("div", { class: "card", id: "llm-usage" }, h("h2", { text: "Sử dụng Claude API (chỉ quản trị nền tảng)" }), h("dl", { class: "kv" },
              h("dt", { text: "Số lần gọi" }), h("dd", { text: fmtNum(data.llm.calls) }),
              h("dt", { text: "Token vào" }), h("dd", { text: fmtNum(data.llm.input) }),
              h("dt", { text: "Token ra" }), h("dd", { text: fmtNum(data.llm.output) }),
              h("dt", { text: "Token đọc từ cache" }), h("dd", { text: fmtNum(data.llm.cache_read) })))
          : h("div", { class: "card", id: "ai-work" }, h("h2", { text: "Trợ lý AI đã làm việc" }), h("dl", { class: "kv" },
              h("dt", { text: "Số lượt trợ lý soạn tin" }), h("dd", { text: fmtNum(data.llm.calls) })))));
  });
}
