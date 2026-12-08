/* Trợ lý Zalo AI admin UI — KPI và hiệu quả.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

// Only measures. Switching it on or off never changes how the AI replies, and no label
// here can stop the AI: "Chưa đạt" is information only.
const KPI_STATUS = { met: ["Đạt", "ok"], not_met: ["Chưa đạt", "warn"], insufficient: ["Chưa đủ dữ liệu", ""] };
const fmtKPI = (v, unit) => (v === null || v === undefined ? "—" : unit === "score" ? Number(v).toFixed(1).replace(".", ",") : Math.round(v * 100) + "%");
const weekLabel = (iso) => { const d = new Date(iso + "T00:00:00"); const e = new Date(d.getTime() + 6 * 864e5); const f = (x) => String(x.getDate()).padStart(2, "0") + "/" + String(x.getMonth() + 1).padStart(2, "0"); return f(d) + " – " + f(e); };

function kpiSpark(values, unit) {
  const W = 96, H = 28, n = values.length;
  const nums = values.map((v) => (v === null || v === undefined ? null : Number(v)));
  const known = nums.filter((v) => v !== null);
  const svg = s("svg", { class: "spark", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Xu hướng 4 tuần: " + values.map((v) => fmtKPI(v, unit)).join(", ") });
  if (!known.length) { svg.append(s("line", { x1: 2, x2: W - 2, y1: H / 2, y2: H / 2, "stroke-dasharray": "3 3" })); return svg; }
  const max = Math.max(...known, unit === "score" ? 5 : 1), min = Math.min(...known, 0);
  const xOf = (i) => 4 + (i * (W - 8)) / Math.max(1, n - 1);
  const yOf = (v) => H - 4 - ((H - 8) * (v - min)) / Math.max(1e-9, max - min);
  const pts = nums.map((v, i) => (v === null ? null : `${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`)).filter(Boolean).join(" ");
  svg.append(s("polyline", { points: pts, fill: "none", "stroke-width": "2", "stroke-linejoin": "round" }));
  nums.forEach((v, i) => { if (v !== null) svg.append(s("circle", { cx: xOf(i).toFixed(1), cy: yOf(v).toFixed(1), r: "2.5" })); });
  return svg;
}

async function viewSettingsKPI(weekParam) {
  current = null;
  await page("KPI và hiệu quả", async () => {
    if (!can("owner")) return h("div", { class: "card" }, h("p", { text: "Chỉ chủ tài khoản xem được trang này." }));
    const q = weekParam ? "?week=" + weekParam : "";
    const data = await api("/api/kpi/" + q);
    const reload = () => viewSettingsKPI(weekParam);
    const patch = async (body, msg) => {
      try { await api("/api/kpi/" + q, { method: "PATCH", body }); if (msg) toast(msg); reload(); }
      catch (e) { toast(e.message, "error"); reload(); }
    };

    // Status bar: switch, week, pilot groups.
    const sw = h("input", { type: "checkbox", id: "kpi_enabled", checked: data.enabled ? true : null });
    sw.addEventListener("change", () => patch({ enabled: sw.checked }, sw.checked ? "Đã bật Theo dõi KPI. Số liệu được ghi từ bây giờ." : "Đã tắt Theo dõi KPI. Số liệu đã ghi vẫn được giữ."));
    const principle = h("p", { class: "muted small", text: "KPI chỉ đo hiệu quả. Bật hay tắt không làm thay đổi cách AI trả lời. Chỉ số chưa đạt thì AI vẫn chạy bình thường, không dừng ứng dụng." });
    const statusBar = h("div", { class: "card stack" },
      h("label", { class: "check", for: "kpi_enabled" }, sw, h("strong", { text: "Theo dõi KPI" })),
      principle);
    if (!data.enabled) {
      return h("div", { class: "stack" }, statusBar,
        h("div", { class: "card stack" }, h("h2", { text: "Đang tắt" }),
          h("p", { class: "small", text: "Khi bật, hệ thống ghi số liệu từ thời điểm bật, không tính lại dữ liệu cũ. Khi tắt, số liệu bị ẩn nhưng không bị xoá." }),
          data.tracking_since ? h("p", { class: "muted small", text: "Đã từng theo dõi từ " + fmtTime(data.tracking_since) + "." }) : null));
    }

    const weekSel = select("kpi_week", Object.fromEntries((data.weeks || []).map((w) => [w, "Tuần " + weekLabel(w)])), data.week_start, { "aria-label": "Tuần đang xem" });
    weekSel.addEventListener("change", () => { location.hash = "#/settings/kpi?week=" + weekSel.value; });
    const groupNote = h("p", { class: "muted small", text: "Nhóm A: kênh có AI trả lời. Nhóm B: kênh do người trả lời (đối chứng). Kênh chưa chọn nhóm được tính là nhóm A." });
    const groupRows = (data.channels || []).map((c) => {
      const sel = select("kpi_group_" + c.id, { A: "A (có AI)", B: "B (người làm)" }, c.group, { "aria-label": "Nhóm của kênh " + c.name });
      sel.addEventListener("change", () => {
        const groups = Object.fromEntries(data.channels.map((x) => [String(x.id), x.group]));
        groups[String(c.id)] = sel.value;
        patch({ channel_groups: groups }, "Đã đổi nhóm của kênh.");
      });
      return h("div", { class: "row spread" }, h("span", { class: "grow", text: c.name }), sel);
    });
    statusBar.append(field("Tuần đang xem", weekSel),
      h("div", { class: "stack" }, h("strong", { class: "small", text: "Nhóm thử nghiệm theo kênh" }), groupNote, ...(groupRows.length ? groupRows : [h("p", { class: "muted small", text: "Chưa có kênh Zalo nào." })])));

    // Six KPIs.
    const provisional = !data.thresholds_approved;
    const kpiTable = h("div", { class: "table-wrap" }, h("table", { class: "data-table kpi-table" },
      h("thead", {}, h("tr", {}, h("th", { text: "KPI" }), h("th", { text: "Nhóm A" }), h("th", { text: "Nhóm B" }), h("th", { text: "Ngưỡng" }), h("th", { text: "Trạng thái" }))),
      h("tbody", {}, ...data.kpis.map((k) => {
        const [label, kind] = KPI_STATUS[k.status] || KPI_STATUS.insufficient;
        const valueB = k.key === "owner_time_saved"
          ? (k.actions_per_conversation_b == null ? "—" : String(k.actions_per_conversation_b.toFixed(1)).replace(".", ",") + " thao tác/HT")
          : fmtKPI(k.value_b, k.unit);
        const valueA = k.key === "owner_time_saved" && k.actions_per_conversation_a != null
          ? fmtKPI(k.value_a, k.unit) + " · " + String(k.actions_per_conversation_a.toFixed(1)).replace(".", ",") + " thao tác/HT"
          : fmtKPI(k.value_a, k.unit);
        return h("tr", {},
          h("td", {}, h("strong", { text: k.name }), h("div", { class: "muted small", text: (k.group === "value" ? "Giá trị · " : "Chặn · ") + k.measure }), k.note ? h("div", { class: "muted small", text: k.note }) : null),
          h("td", { "data-label": "Nhóm A", text: valueA }), h("td", { "data-label": "Nhóm B", text: valueB }),
          h("td", { "data-label": "Ngưỡng" }, h("span", {}, h("span", { class: "small", text: k.threshold_text }), provisional ? h("span", {}, " ", chip("tạm", "info")) : null)),
          h("td", { "data-label": "Trạng thái" }, chip(label, kind)));
      }))));
    const kpiCard = h("div", { class: "card stack" },
      h("div", { class: "row spread" }, h("h2", { text: "Sáu KPI · tuần " + weekLabel(data.week_start) }), provisional ? chip("Ngưỡng tạm, chưa duyệt", "info") : chip("Ngưỡng chính thức", "ok")),
      !data.enough_sample ? h("div", { class: "banner info small", text: `Mỗi nhóm cần ít nhất ${data.min_sample} hội thoại trước khi đánh giá, nên các chỉ số đang ở trạng thái “Chưa đủ dữ liệu”.` }) : null,
      kpiTable,
      h("p", { class: "muted small", text: "“Chưa đạt” chỉ là thông tin: không tắt AI, không chặn trả lời, không gửi cảnh báo khẩn. Trang chỉ hiển thị số tổng hợp, không hiển thị nội dung tin nhắn của khách." }));

    // 4-week trend.
    const trend = data.trend || [];
    const trendCard = h("div", { class: "card stack" }, h("h2", { text: "Xu hướng 4 tuần (nhóm A)" }),
      h("div", { class: "table-wrap" }, h("table", { class: "data-table" },
        h("thead", {}, h("tr", {}, h("th", { text: "KPI" }), ...trend.map((t) => h("th", { text: weekLabel(t.week_start).split(" – ")[0] })), h("th", { text: "" }))),
        h("tbody", {}, ...data.kpis.map((k) => h("tr", {},
          h("td", { text: k.name }),
          ...trend.map((t) => h("td", { text: fmtKPI(t.values[k.key], k.unit) })),
          h("td", {}, kpiSpark(trend.map((t) => t.values[k.key]), k.unit))))))));

    // Sample size.
    const sm = data.sample || { A: {}, B: {} };
    const sampleCard = h("div", { class: "card stack" }, h("h2", { text: "Cỡ mẫu (số hội thoại)" }),
      h("div", { class: "kpis" },
        h("div", { class: "card kpi flat" }, h("div", { class: "value", text: fmtNum(sm.A.week) + " / " + fmtNum(sm.A.total) }), h("div", { class: "label", text: "Nhóm A: tuần này / tổng" })),
        h("div", { class: "card kpi flat" }, h("div", { class: "value", text: fmtNum(sm.B.week) + " / " + fmtNum(sm.B.total) }), h("div", { class: "label", text: "Nhóm B: tuần này / tổng" }))),
      h("p", { class: "muted small", text: `Tối thiểu ${data.min_sample} hội thoại mỗi nhóm. Dưới mức đó thì kéo dài thử nghiệm, chưa kết luận.` }));

    // Weekly report.
    const reportBox = h("div", { class: "stack" });
    const reportBtn = h("button", { class: "btn", text: "Xem báo cáo tuần" });
    reportBtn.addEventListener("click", async () => {
      reportBtn.disabled = true;
      try {
        const r = await api("/api/kpi/report/?week=" + data.week_start);
        const lines = r.kpis.map((k) => h("li", {}, h("strong", { text: k.name + ": " }), h("span", { text: fmtKPI(k.value_a, k.unit) + " (ngưỡng " + k.threshold_text + (r.thresholds_approved ? "" : ", tạm") + ") · " + (KPI_STATUS[k.status] || KPI_STATUS.insufficient)[0] })));
        reportBox.replaceChildren(h("div", { class: "card flat stack report" },
          h("h3", { text: "Báo cáo KPI tuần " + weekLabel(r.week_start) + " · " + r.tenant }),
          h("p", { class: "small", text: `Cỡ mẫu: nhóm A ${r.sample.A.week} hội thoại trong tuần (tổng ${r.sample.A.total}), nhóm B ${r.sample.B.week} (tổng ${r.sample.B.total}).` }),
          h("ul", { class: "small" }, ...lines),
          h("p", { class: "muted small", text: "Tạo lúc " + fmtTime(r.generated_at) + ". KPI chỉ đo hiệu quả, không dừng ứng dụng." }),
          h("button", { class: "btn small ghost", onclick: () => window.print(), text: "In / lưu PDF" })));
      } catch (e) { toast(e.message, "error"); }
      reportBtn.disabled = false;
    });
    const reportCard = h("div", { class: "card stack" }, h("div", { class: "row spread" }, h("h2", { text: "Báo cáo tuần" }), reportBtn), reportBox);

    // Thresholds (every change is logged with date and who changed it).
    const inputs = {};
    const thrFields = data.kpi_defs.map((d) => {
      const isScore = d.unit === "score";
      const val = data.thresholds[d.key];
      inputs[d.key] = h("input", { id: "thr_" + d.key, type: "number", step: isScore ? "0.1" : "1", min: "0", max: isScore ? "5" : "1000", value: isScore ? val : Math.round(val * 100) });
      return field(d.name + (isScore ? " (điểm)" : " (%)"), inputs[d.key]);
    });
    const saveThr = h("button", { class: "btn primary", text: "Lưu ngưỡng" });
    saveThr.addEventListener("click", () => {
      const body = {};
      data.kpi_defs.forEach((d) => { const v = Number(inputs[d.key].value); body[d.key] = d.unit === "score" ? v : v / 100; });
      patch({ thresholds: body }, "Đã lưu ngưỡng. Thay đổi được ghi vào nhật ký.");
    });
    const approve = h("button", { class: "btn ghost", text: provisional ? "Duyệt làm ngưỡng chính thức" : "Đưa về ngưỡng tạm" });
    approve.addEventListener("click", async () => {
      if (provisional && !await askConfirm("Duyệt các ngưỡng hiện tại làm ngưỡng chính thức?")) return;
      patch({ thresholds_approved: provisional }, provisional ? "Đã duyệt ngưỡng chính thức." : "Đã đưa về ngưỡng tạm.");
    });
    const thrCard = h("details", { class: "card" }, h("summary", {}, h("strong", { text: "Ngưỡng KPI" })),
      h("div", { class: "stack" },
        h("p", { class: "muted small", text: "Ngưỡng tạm, chốt sau tuần 2 từ số liệu thật. Mọi thay đổi được ghi nhật ký kèm ngày và người sửa." }),
        ...thrFields, h("div", { class: "row" }, saveThr, approve)));

    return h("div", { class: "stack" }, statusBar, kpiCard, trendCard, sampleCard, reportCard, thrCard);
  });
}

// --- Nhân viên (Staff management) --------------------------------------------------
