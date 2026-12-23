/* Trợ lý Zalo AI admin UI — Cài đặt 5 bước + mẫu theo ngành (V6.0 GĐ4).
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

const START_STEPS = ["industry", "profile", "channel", "alerts", "try"];

// Card on "Hôm nay": open while the setup is not finished, one folded line once it is done.
function startCard(ob) {
  if (!ob || ob.dismissed || !can("admin")) return null;
  if (ob.all_done) {
    return h("details", { class: "card start-done", id: "start-card", "data-done": "1" },
      h("summary", { text: "✓ Đã cài đặt xong 5/5 bước" }),
      h("ol", { class: "steps" }, ob.steps.map((s) => h("li", { class: "done" }, h("a", { href: "#/start?step=" + (START_STEPS.indexOf(s.id) + 1), text: "✓ " + s.label })))));
  }
  const next = ob.steps.findIndex((s) => !s.done);
  const hide = h("button", { class: "btn ghost small", text: "Ẩn" });
  hide.addEventListener("click", async () => {
    try { await api("/api/ops/onboarding/", { method: "POST", body: { mark: "dismissed" } }); viewDashboard(); } catch (e) { toast(e.message, "error"); }
  });
  const list = h("ol", { class: "steps" }, ob.steps.map((s, i) => h("li", { class: s.done ? "done" : i === next ? "now" : "" },
    h("a", { href: "#/start?step=" + (i + 1), text: (s.done ? "✓ " : "") + s.label }))));
  const go = h("a", { class: "btn primary", href: "#/start?step=" + (next + 1), text: "Tiếp tục bước " + (next + 1) + ": " + ob.steps[next].label });
  // Folded once most of the setup is done, so it stops pushing the numbers off the screen.
  const folded = ob.done >= 3;
  const box = h("details", { class: "card stack", id: "start-card", open: folded ? null : "" },
    h("summary", { class: "row spread" }, h("strong", { text: "🚀 Cài đặt trợ lý: " + ob.done + "/5 bước" + (folded ? " · còn: " + ob.steps.filter((x) => !x.done).map((x) => x.label).join(", ") : "") }), hide),
    list, go);
  return box;
}

async function viewStart(stepParam) {
  current = null;
  const step = Math.min(5, Math.max(1, Number(stepParam) || 0)) || null;
  await page("Cài đặt trợ lý", async () => {
    const ob = await api("/api/ops/onboarding/");
    const n = step || (ob.steps.findIndex((s) => !s.done) + 1) || 5;
    const go = (k) => { location.hash = "#/start?step=" + k; };
    const progress = h("ol", { class: "steps wizard", "aria-label": "Các bước cài đặt" }, ob.steps.map((s, i) =>
      h("li", { class: (s.done ? "done " : "") + (i + 1 === n ? "now" : ""), "aria-current": i + 1 === n ? "step" : null },
        h("a", { href: "#/start?step=" + (i + 1), text: (i + 1) + ". " + s.label + (s.done ? " ✓" : "") }))));
    const body = await START_BUILDERS[n - 1](ob, () => go(Math.min(5, n + 1)));
    const nav = h("div", { class: "row spread wizard-nav" },
      n > 1 ? h("a", { class: "btn ghost", href: "#/start?step=" + (n - 1), text: "← Quay lại" }) : h("span"),
      n < 5 ? h("a", { class: "btn", href: "#/start?step=" + (n + 1), id: "wizard-next", text: ob.steps[n - 1].done ? "Tiếp tục →" : "Để sau, bước tiếp →" })
        : h("a", { class: "btn primary", href: "#/", text: "Về trang Hôm nay" }));
    return h("div", { class: "stack" }, h("p", { class: "muted small", text: "Bước " + n + "/5 · đã xong " + ob.done + "/5" }), progress, body, nav);
  });
}

const START_BUILDERS = [
  // 1. Industry template
  async (ob, next) => {
    const cards = ob.templates.map((t) => {
      const btn = h("button", { class: "btn block" + (ob.industry === t.code ? "" : " primary"), text: ob.industry === t.code ? "Đang dùng mẫu này, áp dụng lại" : "Dùng mẫu này", disabled: can("owner") ? null : true });
      btn.addEventListener("click", async () => {
        try {
          const r = await api("/api/ops/onboarding/template/", { method: "POST", body: { industry: t.code } });
          toast(r.applied.length ? "Đã điền sẵn " + r.applied.length + " mục cho ngành " + t.name + (r.kept.length ? ". Giữ nguyên " + r.kept.length + " mục bạn đã viết." : ".") : "Hồ sơ của bạn đã có đủ, không thay đổi gì.");
          next();
        } catch (e) { toast(e.message, "error"); }
      });
      return h("div", { class: "card stack template-card" + (ob.industry === t.code ? " selected" : ""), "data-industry": t.code },
        h("h3", { text: t.name }), h("p", { class: "muted small", text: t.summary }), btn);
    });
    return h("div", { class: "stack" },
      h("div", { class: "card" }, h("h2", { text: "Bạn kinh doanh lĩnh vực nào?" }),
        h("p", { class: "muted small", text: "Chọn một mẫu để điền sẵn nghề nghiệp, lĩnh vực tư vấn, giọng điệu và câu chào. Mẫu chỉ điền vào ô còn trống, không ghi đè nội dung bạn đã viết, và không có giá: giá luôn do bạn chốt." })),
      h("div", { class: "plan-grid" }, cards),
      can("owner") ? null : h("p", { class: "muted small", text: "Chỉ chủ tài khoản được áp dụng mẫu." }),
      h("button", { class: "btn ghost", text: "Ngành khác: tôi tự điền", onclick: () => { location.hash = "#/settings/ai"; } }));
  },
  // 2. Owner + assistant
  async (ob, next) => {
    const [profile, control] = await Promise.all([api("/api/ai/profile/"), api("/api/ai/control/")]);
    const t = ob.templates.find((x) => x.code === ob.industry);
    const ro = !can("owner");
    const f = {
      owner_name: h("input", { id: "w_owner_name", value: profile.owner_name || "", placeholder: "Khách gọi bạn là gì? Ví dụ: Sơn", disabled: ro || null }),
      owner_gender: select("w_owner_gender", L.owner_gender, profile.owner_gender || "", { disabled: ro || null }),
      occupation: h("input", { id: "w_occupation", value: profile.occupation || "", placeholder: "Ví dụ: Spa chăm sóc da", disabled: ro || null }),
      speak_as: select("w_speak_as", L.speak_as, control.speak_as || "owner", { disabled: ro || null }),
      assistant_name: h("input", { id: "w_assistant_name", value: control.assistant_name || "", placeholder: "Ví dụ: Trợ lý của Spa Hoa Mai", disabled: ro || null }),
      knowledge: h("textarea", { id: "w_knowledge", value: profile.custom_knowledge || "", rows: "6", placeholder: "Viết ngắn: dịch vụ, giờ mở cửa, địa chỉ, khung giá, câu khách hay hỏi...", disabled: ro || null }),
    };
    const save = h("button", { class: "btn primary", text: "Lưu và tiếp tục", disabled: ro || null });
    save.addEventListener("click", async () => {
      if (!f.owner_name.value.trim() || !f.occupation.value.trim()) return toast("Hãy điền tên và nghề nghiệp.", "error");
      try {
        await api("/api/ai/profile/", { method: "PATCH", body: { owner_name: f.owner_name.value.trim(), owner_gender: f.owner_gender.value, occupation: f.occupation.value.trim(), custom_knowledge: f.knowledge.value } });
        await api("/api/ai/control/", { method: "PATCH", body: { speak_as: f.speak_as.value, assistant_name: f.assistant_name.value.trim() } });
        toast("Đã lưu."); next();
      } catch (e) { toast(e.message, "error"); }
    });
    return h("div", { class: "card stack" },
      h("h2", { text: "Giới thiệu bạn và trợ lý" }),
      field("Tên của bạn", f.owner_name), field("Giới tính", f.owner_gender), field("Nghề nghiệp / lĩnh vực", f.occupation),
      field("Trợ lý nói với khách như thế nào?", f.speak_as), field("Tên trợ lý (khi trợ lý tự giới thiệu)", f.assistant_name),
      field("Kiến thức riêng cho trợ lý", f.knowledge),
      t ? h("div", { class: "banner info stack-tight" }, h("strong", { text: "Gợi ý nên viết (" + t.name + "):" }), h("ul", { class: "plain small" }, t.knowledge_outline.map((x) => h("li", { text: "• " + x })))) : null,
      h("p", { class: "muted small" }, "Thêm chi tiết sau ở ", h("a", { href: "#/settings/ai", text: "Cài đặt › Trợ lý AI" }), "."),
      ro ? h("p", { class: "muted small", text: "Chỉ chủ tài khoản được sửa phần này." }) : save);
  },
  // 3. Connect Zalo
  async (ob) => {
    const done = ob.steps[2].done;
    return h("div", { class: "card stack" },
      h("h2", { text: "Kết nối tài khoản Zalo" }),
      done ? h("div", { class: "banner ok", text: "Đã có tài khoản Zalo đang hoạt động." }) : null,
      h("p", { class: "small", text: "Chọn loại tài khoản: Zalo cá nhân (quét mã QR bằng điện thoại), Zalo OA (trang doanh nghiệp) hoặc Zalo Bot. Không chắc thì chọn Zalo cá nhân." }),
      h("p", { class: "muted small" }, "Khác nhau thế nào? ", h("a", { href: "#/help/terms", text: "Xem giải thích" }), "."),
      can("admin") ? h("a", { class: "btn primary", href: "#/channels/connect", text: done ? "Kết nối thêm tài khoản" : "Kết nối tài khoản Zalo" }) : h("p", { class: "muted small", text: "Nhờ quản trị viên kết nối." }));
  },
  // 4. Urgent alerts
  async (ob, next) => {
    const ok = h("button", { class: "btn primary", text: "Xong bước này" });
    ok.addEventListener("click", async () => {
      try { await api("/api/ops/onboarding/", { method: "POST", body: { mark: "alerts" } }); next(); } catch (e) { toast(e.message, "error"); }
    });
    return h("div", { class: "card stack" },
      h("h2", { text: "Nhận cảnh báo khẩn" }),
      h("p", { class: "small", text: "Trợ lý báo ngay khi: khách cần người thật, kênh Zalo ngừng hoạt động, hoặc có khách tiềm năng nóng. Bật thông báo trên trình duyệt này và (nên) chọn tài khoản Zalo gửi cảnh báo cho bạn." }),
      notifyToggle(),
      h("a", { class: "btn", href: "#/settings/alerts", text: "Cài đặt cảnh báo qua Zalo" }),
      ok);
  },
  // 5. Try it
  async (ob) => {
    const ok = h("button", { class: "btn primary", text: "Tôi đã thử, hoàn tất" });
    ok.addEventListener("click", async () => {
      try { await api("/api/ops/onboarding/", { method: "POST", body: { mark: "tried" } }); toast("Hoàn tất cài đặt. Trợ lý đã sẵn sàng!"); location.hash = "#/"; } catch (e) { toast(e.message, "error"); }
    });
    return h("div", { class: "card stack" },
      h("h2", { text: "Thử trợ lý trả lời" }),
      ob.steps[4].done ? h("div", { class: "banner ok", text: "Trợ lý đã trả lời ít nhất một tin." }) : null,
      h("ol", { class: "small stack-tight" },
        h("li", { text: "Dùng một tài khoản Zalo khác (của người nhà, đồng nghiệp) nhắn vào tài khoản vừa kết nối, ví dụ: “Cho mình hỏi giờ mở cửa?”" }),
        h("li", {}, "Mở ", h("a", { href: "#/conversations", text: "Hội thoại" }), " để xem trợ lý trả lời gì."),
        h("li", { text: "Chưa vừa ý? Sửa Kiến thức riêng hoặc giọng điệu ở Cài đặt › Trợ lý AI rồi thử lại." })),
      ok);
  },
];
