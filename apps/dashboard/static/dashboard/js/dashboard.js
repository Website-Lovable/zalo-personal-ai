/* Trợ lý Zalo AI admin UI — Tổng quan (home) page and its charts.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

async function viewDashboard() {
  current = { live: () => viewDashboard() };
  await page("Hôm nay", async () => {
    const [stats, data, activity, onboarding, healthBanner, quota, billing] = await Promise.all([
      api("/api/dashboard/stats/"), api("/api/dashboard/analytics/?days=7"), api("/api/dashboard/activity/?limit=15"),
      api("/api/ops/onboarding/").catch(() => null), healthStrip(),
      can("admin") ? api("/api/ops/quota/").catch(() => null) : Promise.resolve(null),
      can("admin") ? api("/api/billing/status/").catch(() => null) : Promise.resolve(null),
    ]);
    setStats(stats);
    // `help` says in one line what the number counts and where it is counted from.
    const kpi = (value, text, href, alert, help) => h(href ? "a" : "div", { class: "card kpi list-item" + (alert ? " alert" : ""), href, title: help || null },
      h("div", { class: "value", text: typeof value === "string" ? value : fmtNum(value) }), h("div", { class: "label", text }), help ? h("div", { class: "help", text: help }) : null);
    const control = can("admin") && !stats.emergency_stop
      ? h("div", { class: "card row spread" }, h("div", { class: "grow" }, h("h2", { text: "Dừng khẩn cấp" }), h("p", { class: "muted small", text: "Tắt ngay mọi tin AI tự gửi trên tất cả kênh." })), h("button", { class: "btn danger", onclick: emergencyStop, text: "Dừng AI" }))
      : null;
    // Health first: a stopped channel means customers get no answer at all.
    const restricted = stats.channels_restricted ? h("a", { class: "banner warn", href: "#/channels", text: "⚠ " + stats.channels_restricted + " kênh Zalo đang bị hạn chế, AI không trả lời được trên kênh đó. Xem chi tiết →" }) : null;
    const idle = can("admin") && stats.channels > stats.channels_active + (stats.channels_restricted || 0)
      ? h("a", { class: "banner info", href: "#/channels", text: (stats.channels - stats.channels_active - (stats.channels_restricted || 0)) + " kênh chưa hoạt động (chưa kết nối hoặc đang tạm dừng). Xem →" }) : null;
    // V6.0 GĐ4: the 5-step setup replaces the old 4-item checklist.
    const onboardingWidget = startCard(onboarding);
    const work = stats.work_total || 0;
    const workCard = h("a", { class: "card work-cta" + (work ? " alert" : " calm compact"), href: "#/work" },
      h("div", { class: "value", text: work ? fmtNum(work) : "✓" }),
      h("div", { class: "grow" },
        h("strong", { text: work ? "việc đang chờ bạn" : "Không có việc nào chờ bạn" }),
        h("div", { class: "small muted", text: work
          ? [stats.pending_escalations ? stats.pending_escalations + " khách cần người" : null,
             (stats.pending_approvals - stats.pending_escalations) ? (stats.pending_approvals - stats.pending_escalations) + " tin chờ duyệt" : null,
             stats.pending_owner_sends ? stats.pending_owner_sends + " tin chủ tự gửi" : null,
             stats.pending_group_drafts ? stats.pending_group_drafts + " tin nhóm" : null].filter(Boolean).join(" · ")
          : stats.emergency_stop ? "AI đang dừng, không tự trả lời khách."
            : stats.channels_active ? "AI đang trực trên " + stats.channels_active + " kênh Zalo. Việc mới sẽ hiện ở đây."
              : "Chưa có kênh Zalo nào đang chạy nên AI chưa trả lời ai." })),
      h("span", { class: "muted", text: "›" }));
    // "Cần làm ngay" comes first: waiting work, then anything that stops the AI answering.
    const urgent = [workCard, freeBanner(billing), trialBanner(billing), healthBanner || restricted, healthBanner ? null : idle, quota ? quotaCard(quota, { compact: true }) : null].filter(Boolean);
    return h("div", { class: "stack" },
      h("section", { class: "stack today-now", id: "today-now", "aria-label": "Cần làm ngay" },
        h("h2", { class: "today-now-title", text: work || urgent.length > 1 ? "Cần làm ngay" : "Cần làm ngay: không có việc nào" }), ...urgent),
      onboardingWidget,
      // Đợt A: the value card only ever counts real data, so it goes ABOVE the demo banner —
      // "số liệu bên dưới gồm cả dữ liệu demo" then says the truth about what follows it.
      valueCard(stats),
      demoNotice(stats),
      h("div", { class: "kpis" },
        kpi(stats.hot_leads_open || 0, "🔥 Lead nóng đang mở", "#/conversations?view=hot", (stats.hot_leads_open || 0) > 0, "Hội thoại chưa lưu trữ mà AI thấy khách muốn mua."),
        kpi(stats.messages_in_today, "Tin đến hôm nay", "#/conversations", false, "Tin khách nhắn từ 0 giờ hôm nay."),
        kpi(stats.ai_auto_sent_today, "AI tự trả lời hôm nay", can("team_lead") ? "#/analytics" : null, false, "Tin AI tự gửi từ 0 giờ hôm nay, không tính tin chờ duyệt."),
        kpi(stats.conversations_taken_over, "Đang tiếp quản", "#/conversations?view=takeover", false, "Hội thoại chưa lưu trữ mà người đang trả lời, AI im lặng.")),
      h("details", { class: "card more-stats" },
        h("summary", { text: "Số liệu khác" }),
        h("div", { class: "kpis" },
          kpi(stats.conversations_assigned || 0, "Hội thoại có nhân viên", "#/conversations", false, "Hội thoại chưa lưu trữ đã giao cho một nhân viên."),
          kpi(stats.contacts_with_consent + "/" + stats.contacts, "Liên hệ đồng ý liên hệ", "#/contacts", false, "Số liên hệ đã đồng ý / tổng số liên hệ."),
          kpi(stats.channels_active + "/" + stats.channels, "Kênh hoạt động", can("admin") ? "#/channels" : null, false, "Kênh Zalo đang chạy / tổng số kênh."),
          kpi(stats.my_pending_approvals || 0, "Tin chờ duyệt giao cho tôi", "#/approvals", false, "Một phần của \"việc đang chờ bạn\" ở trên, chỉ phần giao cho tài khoản này."))),
      control,
      demoSwitch(stats),
      h("div", { class: "grid-2" },
        h("div", { class: "card" }, h("h2", { text: "Tin nhắn 7 ngày" }), messageChart(data)),
        h("div", { class: "card" }, h("h2", { text: "Hoạt động gần đây" }), activityList(activity.results))));
  });
}

// Demo data is hidden by default; the switch (admin) is saved per tenant and changes every number.
function demoNotice(stats) {
  return stats.show_demo ? h("div", { class: "banner info small", id: "demo-notice", text: "Đang hiện cả dữ liệu demo (mẫu chạy thử). Mọi số liệu và danh sách bên dưới gồm cả dữ liệu demo." }) : null;
}
function demoSwitch(stats) {
  const box = h("input", { type: "checkbox", id: "show-demo", checked: stats.show_demo ? "" : null, disabled: can("admin") ? null : true });
  box.checked = !!stats.show_demo;
  box.addEventListener("change", async () => {
    try { await api("/api/dashboard/preferences/", { method: "PATCH", body: { show_demo: box.checked } }); await loadStats(); viewDashboard(); }
    catch (e) { box.checked = !box.checked; toast(e.message, "error"); }
  });
  return h("label", { class: "card demo-toggle small muted", for: "show-demo", title: "Dữ liệu demo là dữ liệu mẫu chạy thử, luôn tách khỏi khách thật." }, box, h("span", { text: "Hiện dữ liệu demo (mặc định ẩn)" }));
}

// Half of an odd maximum is not a whole number of messages: leave that line unlabelled instead
// of printing a rounded value twice ("1 1 0").
const axisLabel = (max, i) => { const v = max * (1 - i / 2); return Number.isInteger(v) || max >= 10 ? String(Math.round(v)) : ""; };

function messageChart(data) {
  const W = 320, H = 150, pad = 22, n = data.days.length;
  const series = [["inbound", "var(--muted)", "Tin đến"], ["ai_sent", "var(--primary)", "AI tự gửi"], ["approved_sent", "var(--ok)", "Đã duyệt gửi"]];
  const max = Math.max(1, ...series.flatMap(([k]) => data.messages[k]));
  const slot = (W - pad) / n, bw = Math.max(3, (slot - 6) / series.length);
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Biểu đồ tin nhắn theo ngày" });
  for (let i = 0; i <= 2; i++) {
    const y = 8 + ((H - 30) * i) / 2;
    svg.append(s("line", { x1: pad, x2: W, y1: y, y2: y, stroke: "var(--border)" }));
    svg.append(s("text", { x: 0, y: y + 3 }, axisLabel(max, i)));
  }
  data.days.forEach((day, i) => {
    series.forEach(([key, color], j) => {
      const v = data.messages[key][i];
      const bh = ((H - 30) * v) / max;
      const rect = s("rect", { x: pad + i * slot + 3 + j * bw, y: 8 + (H - 30) - bh, width: bw - 1, height: Math.max(0, bh), fill: color, rx: 1 });
      rect.append(s("title", {}, `${day}: ${v}`));
      svg.append(rect);
    });
    svg.append(s("text", { x: pad + i * slot + slot / 2, y: H - 6, "text-anchor": "middle" }, day.slice(8, 10) + "/" + day.slice(5, 7)));
  });
  const legend = h("div", { class: "legend" }, series.map(([, color, name]) => h("span", {}, h("i", { style: null, "data-color": color }), name)));
  // CSP forbids inline styles from attributes in strict mode; set colors via JS instead.
  legend.querySelectorAll("i").forEach((el) => { el.style.background = el.dataset.color; });
  return h("div", {}, svg, legend);
}

function lineChart(days, series) {
  const W = 320, H = 110, pad = 28, n = days.length;
  const max = Math.max(1, ...series.flatMap((sr) => sr.values));
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Biểu đồ xu hướng" });
  for (let i = 0; i <= 2; i++) {
    const y = 8 + ((H - 25) * i) / 2;
    svg.append(s("line", { x1: pad, x2: W, y1: y, y2: y, stroke: "var(--border)" }));
    svg.append(s("text", { x: 0, y: y + 3 }, axisLabel(max, i)));
  }
  const xOf = (i) => pad + (i + 0.5) * (W - pad) / n;
  const yOf = (v) => 8 + (H - 25) * (1 - v / max);
  series.forEach(({ values, color }) => {
    const pts = values.map((v, i) => `${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(" ");
    svg.append(s("polyline", { points: pts, fill: "none", "stroke-width": "2", "stroke-linejoin": "round" }));
    svg.lastElementChild.style.stroke = color;
  });
  const step = Math.max(1, Math.floor(n / 7));
  days.forEach((day, i) => {
    if (i % step === 0 || i === n - 1)
      svg.append(s("text", { x: xOf(i).toFixed(1), y: H - 6, "text-anchor": "middle" }, day.slice(8, 10) + "/" + day.slice(5, 7)));
  });
  const legend = h("div", { class: "legend" }, series.map(({ color, name }) => h("span", {}, h("i", { "data-color": color }), name)));
  legend.querySelectorAll("i").forEach((el) => { el.style.background = el.dataset.color; });
  return h("div", {}, svg, legend);
}

function bars(entries, labeler) {
  const max = Math.max(1, ...entries.map(([, v]) => v));
  return h("div", { class: "bars" }, entries.map(([k, v]) => {
    const fill = h("div", { class: "fill" });
    fill.style.width = (100 * v) / max + "%";
    return h("div", { class: "bar-row" }, h("span", { class: "ellipsis", text: labeler(k) }), h("div", { class: "track" }, fill), h("span", { class: "num", text: fmtNum(v) }));
  }));
}

function activityList(items) {
  if (!items.length) return empty("Chưa có hoạt động.");
  return h("div", { class: "list" }, items.map((it) => h("div", { class: "row small" },
    h("span", { class: "grow", text: it.label + (it.user ? " · " + it.user : "") }),
    h("span", { class: "muted", text: fmtTime(it.at) }))));
}
