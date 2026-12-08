/* Trợ lý Zalo AI admin UI — Cài đặt: menu, Trợ lý AI, Quy tắc trả lời, Tích hợp AIVA.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

// More (mobile) --------------------------------------------------------------------
function viewMore() {
  current = null;
  const items = navItems().filter((item) => item.desktop);
  mount(shell("Thêm", h("div", { class: "list" }, items.map((item) => h("a", { class: "card list-item row", href: item.href },
    icon(item.icon), h("span", { class: "grow", text: item.name }),
    item.badge && state.stats && state.stats[item.badge] ? h("span", { class: "badge", text: state.stats[item.badge] }) : null,
    h("span", { class: "muted", text: "›" }))))));
}

// Settings --------------------------------------------------------------------------
function viewSettings() {
  current = null;
  const items = [
    ["#/settings/ai", "Trợ lý AI", "Hồ sơ chủ tài khoản, phong cách giao tiếp, công khai là trợ lý"],
    ["#/settings/rules", "Quy tắc trả lời", "Khi nào AI tự trả lời, khi nào cần duyệt"],
    ["#/settings/aiva", "Tích hợp AIVA", "Chế độ, hàng đợi sự kiện, nhật ký trao đổi"],
    ["#/settings/account", "Tài khoản & người dùng", "Thông tin tenant, người dùng và vai trò"],
    can("owner") ? ["#/settings/kpi", "KPI và hiệu quả", "Đo hiệu quả trợ lý AI theo tuần (mặc định tắt)"] : null,
    can("admin") ? ["#/settings/staff", "Nhân viên", "Mời nhân viên, phân quyền, kênh phụ trách"] : null,
    can("admin") ? ["#/settings/audit", "Nhật ký hệ thống", "Lịch sử thao tác của tất cả người dùng"] : null,
    can("admin") ? ["#/settings/alerts", "Cảnh báo khẩn", "Báo ngay qua Zalo và trình duyệt khi khách cần người, kênh ngừng, có khách nóng"] : null,
    can("admin") ? ["#/start", "Cài đặt 5 bước", "Chọn mẫu theo ngành, giới thiệu trợ lý, kết nối Zalo, nhận cảnh báo, thử trả lời"] : null,
    ["#/help/terms", "Giải thích thuật ngữ", "Các từ trong ứng dụng, giải thích bằng lời thường"],
  ].filter(Boolean);
  mount(shell("Cài đặt", h("div", { class: "list" }, items.map(([href, t, d]) => h("a", { class: "card list-item", href }, h("strong", { text: t }), h("div", { class: "muted small", text: d }))))));
}

const lines = (v) => (Array.isArray(v) ? v.join("\n") : "");
const TONE_GROUPS = ["family", "friend", "colleague", "customer", "partner", "acquaintance", "unknown"];
const TONE_HINT = { family: "Ví dụ: ấm áp, gọi con là con, hay dặn dò", friend: "Ví dụ: thoải mái, hay đùa, xưng mình/cậu", colleague: "Ví dụ: ngắn gọn, đi thẳng việc", customer: "Ví dụ: lịch sự, xưng anh/em, tư vấn tận tình", partner: "Ví dụ: chuyên nghiệp, rõ ràng", acquaintance: "Ví dụ: thân thiện, lịch sự", unknown: "Ví dụ: lịch sự, hỏi xem cần giúp gì" };
const toList = (v) => v.split("\n").map((x) => x.trim()).filter(Boolean);

async function viewSettingsAI() {
  current = null;
  await page("Trợ lý AI", async () => {
    const [profile, style, control] = await Promise.all([api("/api/ai/profile/"), api("/api/ai/style/"), api("/api/ai/control/")]);
    const ro = !can("admin");
    const f = {
      owner_name: h("input", { id: "owner_name", value: profile.owner_name || "", placeholder: "Ví dụ: Sơn" }),
      owner_gender: select("owner_gender", L.owner_gender, profile.owner_gender || ""),
      occupation: h("input", { id: "occupation", value: profile.occupation || "" }),
      expertise: h("textarea", { id: "expertise", value: lines(profile.expertise_areas) }),
      education: h("input", { id: "education", value: profile.education || "", placeholder: "Ví dụ: Thạc sĩ Quản trị kinh doanh" }),
      traits: h("textarea", { id: "personality_traits", value: lines(profile.personality_traits), placeholder: "Vui vẻ\nThẳng thắn\nQuan tâm gia đình" }),
      values: h("textarea", { id: "values_and_beliefs", value: profile.values_and_beliefs || "", placeholder: "Ví dụ: Giữ chữ tín, khách hàng là người nhà" }),
      knowledge: h("textarea", { id: "custom_knowledge", value: profile.custom_knowledge || "", placeholder: "Dịch vụ, khung giá, câu hỏi khách hay hỏi, địa chỉ văn phòng, lịch làm việc..." }),
      knowledge_url: h("input", { id: "knowledge_url", type: "url", value: profile.knowledge_url || "", placeholder: "Ví dụ: https://aitangtoc.com" }),
      avoid: h("textarea", { id: "topics_to_avoid", value: lines(profile.topics_to_avoid) }),
      formality: h("input", { id: "formality", type: "number", min: "1", max: "10", value: style.formality_level }),
      emoji: select("emoji_usage", L.emoji, style.emoji_usage),
      greeting: h("input", { id: "greeting", value: style.typical_greeting || "" }),
      farewell: h("input", { id: "farewell", value: style.typical_farewell || "" }),
      samples: h("textarea", { id: "samples", value: lines(style.sample_messages) }),
      phrases: h("textarea", { id: "language_patterns", value: lines((style.language_patterns || {}).phrases), placeholder: "nhé\nok em\ncảm ơn em nhiều" }),
      tone: Object.fromEntries(TONE_GROUPS.map((k) => [k, h("input", { id: "tone_" + k, value: (style.tone_by_relationship || {})[k] || "", placeholder: TONE_HINT[k] })])),
      disclose: h("input", { type: "checkbox", id: "disclose", checked: control.disclose_ai_when_asked ? true : null }),
      handoff: select("handoff_style", L.handoff_style, control.handoff_style || "natural"),
      speak_as: select("speak_as", L.speak_as, control.speak_as || "owner"),
      assistant_name: h("input", { id: "assistant_name", value: control.assistant_name || "", placeholder: "Ví dụ: Trợ lý AI của Cô Ưng Quyên" }),
    };
    if (ro) [...Object.values(f), ...Object.values(f.tone)].forEach((el) => { el.disabled = true; });
    const save = h("button", { class: "btn primary block", text: "Lưu" });
    save.addEventListener("click", async () => {
      save.disabled = true;
      try {
        await api("/api/ai/profile/", { method: "PATCH", body: { owner_name: f.owner_name.value.trim(), owner_gender: f.owner_gender.value, occupation: f.occupation.value, expertise_areas: toList(f.expertise.value), education: f.education.value.trim(), personality_traits: toList(f.traits.value), values_and_beliefs: f.values.value.trim(), custom_knowledge: f.knowledge.value, knowledge_url: f.knowledge_url.value.trim(), topics_to_avoid: toList(f.avoid.value) } });
        const tone = Object.fromEntries(Object.entries(f.tone).map(([k, el]) => [k, el.value.trim()]).filter(([, v]) => v));
        const patterns = { ...(style.language_patterns || {}), phrases: toList(f.phrases.value) };
        await api("/api/ai/style/", { method: "PATCH", body: { formality_level: Number(f.formality.value), emoji_usage: f.emoji.value, typical_greeting: f.greeting.value, typical_farewell: f.farewell.value, sample_messages: toList(f.samples.value), language_patterns: patterns, tone_by_relationship: tone } });
        await api("/api/ai/control/", { method: "PATCH", body: { disclose_ai_when_asked: f.disclose.checked, handoff_style: f.handoff.value, speak_as: f.speak_as.value, assistant_name: f.assistant_name.value.trim() } });
        toast("Đã lưu cài đặt AI.");
      } catch (e) { toast(e.message, "error"); }
      save.disabled = false;
    });
    return h("div", { class: "stack" },
      h("div", { class: "banner info" }, "Bộ não Zalo AI (cách trả lời tự nhiên như người thật, xưng hô, an toàn, khi nào chờ bạn duyệt) đã áp dụng sẵn cho mọi tài khoản. Phần dưới đây chỉ để AI hiểu thêm về bạn: bạn là ai, làm nghề gì, nói chuyện thế nào. Không cần dán lại quy tắc của bộ não."),
      h("div", { class: "card" }, h("h2", { text: "Hồ sơ chủ tài khoản" }),
        field("Tên của bạn (AI dùng khi nhắc tới bạn với người nhắn)", f.owner_name),
        field("Giới tính (để AI xưng bố/mẹ, anh/chị cho đúng)", f.owner_gender),
        field("Nghề nghiệp / vai trò", f.occupation), field("Lĩnh vực chuyên môn (mỗi dòng một mục)", f.expertise),
        field("Học vấn", f.education), field("Tính cách (mỗi dòng một nét)", f.traits), field("Quan điểm, giá trị sống", f.values),
        field("Kiến thức riêng AI cần biết (dịch vụ, khung giá, câu hỏi thường gặp...)", f.knowledge),
        field("Trang web của bạn (AI tự đọc mỗi tuần để trả lời về tổ chức của bạn trước khi tìm trên mạng)", f.knowledge_url),
        h("p", { class: "muted", text: profile.knowledge_site_error ? "Chưa đọc được trang: " + profile.knowledge_site_error : (profile.knowledge_site_fetched_at ? "AI đã đọc trang lúc " + new Date(profile.knowledge_site_fetched_at).toLocaleString("vi-VN") + " (" + (profile.knowledge_site_text || "").length + " ký tự)." : (profile.knowledge_url ? "AI sẽ đọc trang trong ít phút sau khi lưu." : "")) }),
        field("Chủ đề tránh nói (mỗi dòng một mục)", f.avoid)),
      h("div", { class: "card" }, h("h2", { text: "Phong cách giao tiếp" }),
        field("Mức trang trọng (1–10)", f.formality), field("Dùng emoji", f.emoji), field("Câu chào quen dùng", f.greeting),
        field("Câu kết quen dùng", f.farewell), field("Từ ngữ, cách nói hay dùng (mỗi dòng một mục)", f.phrases),
        field("Tin mẫu của bạn (mỗi dòng một tin)", f.samples)),
      h("div", { class: "card" }, h("h2", { text: "Giọng điệu với từng nhóm người" }),
        h("p", { class: "muted small", text: "Để trống nếu muốn AI tự nhận ra. AI dùng dòng đúng với mối quan hệ của người đang nhắn (sửa ở trang Liên hệ)." }),
        ...TONE_GROUPS.map((k) => field(L.relationship[k], f.tone[k]))),
      h("div", { class: "card stack" }, field("AI trả lời với vai trò", f.speak_as),
        field("Tên trợ lý (khi trả lời với vai trò trợ lý)", f.assistant_name),
        field("Khi nào AI chuyển cho bạn duyệt", f.handoff),
        h("label", { class: "check", for: "disclose" }, f.disclose, "Khi khách hỏi thật lòng, trợ lý nói mình là trợ lý AI của bạn")),
      ro ? h("p", { class: "muted small", text: "Bạn chỉ có quyền xem." }) : save);
  });
}

async function viewSettingsRules() {
  current = null;
  await page("Quy tắc trả lời", async () => {
    const [rules, groups] = await Promise.all([api("/api/permissions/rules/"), api("/api/contact-groups/")]);
    const groupName = Object.fromEntries(groups.results.map((g) => [g.id, g.name]));
    const list = rules.results.length ? h("div", { class: "list" }, rules.results.map((r) => h("article", { class: "card stack" },
      h("div", { class: "row" }, h("strong", { class: "grow", text: r.name }), chip("ưu tiên " + r.priority), r.is_active ? chip("Đang bật", "ok") : chip("Tắt")),
      h("div", { class: "row small" }, chip(label("rule_action", r.action), r.action === "auto_reply" ? "info" : "warn"),
        r.contact_group ? chip("Nhóm: " + (groupName[r.contact_group] || r.contact_group)) : null,
        r.time_range_start ? chip(r.time_range_start.slice(0, 5) + "–" + r.time_range_end.slice(0, 5)) : null,
        (r.keyword_triggers || []).length ? chip("Từ khóa: " + r.keyword_triggers.join(", ")) : null),
      can("admin") ? h("div", { class: "row" },
        h("button", { class: "btn small", onclick: async () => { try { await api(`/api/permissions/rules/${r.id}/`, { method: "PATCH", body: { is_active: !r.is_active } }); viewSettingsRules(); } catch (e) { toast(e.message, "error"); } }, text: r.is_active ? "Tắt" : "Bật" }),
        h("button", { class: "btn small ghost", onclick: async () => { if (!await askConfirm("Xóa quy tắc “" + r.name + "”?")) return; try { await api(`/api/permissions/rules/${r.id}/`, { method: "DELETE" }); viewSettingsRules(); } catch (e) { toast(e.message, "error"); } }, text: "Xóa" })) : null))) : empty("Chưa có quy tắc.");
    let form = null;
    if (can("admin")) {
      const name = h("input", { id: "rule_name", placeholder: "Ví dụ: Khách hàng hỏi giá cần duyệt" });
      const action = select("rule_action", L.rule_action, "need_approval");
      const group = select("rule_group", { "": "— Mọi liên hệ —", ...groupName }, "");
      const keywords = h("input", { id: "rule_keywords", placeholder: "giá, báo giá, hợp đồng" });
      const priority = h("input", { id: "rule_priority", type: "number", value: "10" });
      const add = h("button", { class: "btn primary block", text: "Thêm quy tắc" });
      add.addEventListener("click", async () => {
        if (!name.value.trim()) return toast("Cần đặt tên quy tắc.", "error");
        try {
          await api("/api/permissions/rules/", { method: "POST", body: { name: name.value, action: action.value, contact_group: group.value ? Number(group.value) : null, keyword_triggers: keywords.value.split(",").map((x) => x.trim()).filter(Boolean), priority: Number(priority.value) || 0 } });
          toast("Đã thêm quy tắc."); viewSettingsRules();
        } catch (e) { toast(e.message, "error"); }
      });
      form = h("div", { class: "card" }, h("h2", { text: "Thêm quy tắc" }), field("Tên", name), field("Hành động", action), field("Áp dụng cho nhóm", group), field("Từ khóa kích hoạt (phân cách bằng dấu phẩy)", keywords), field("Độ ưu tiên (cao hơn xét trước)", priority), h("div", { class: "field" }, add));
    }
    return h("div", { class: "stack" },
      h("p", { class: "muted small", text: "Hỏi về giá, hợp đồng, tiền luôn cần người duyệt; khách đòi gặp người luôn được chuyển cho người, bất kể quy tắc." }),
      list, form);
  });
}

// Phase 6: real-data (live) enrollment of this tenant — review, owner acknowledgement, stop.
function liveCard(lv) {
  const en = lv.enrollment;
  const stText = { acknowledged: "Chủ tài khoản đã xác nhận — chờ vận hành kích hoạt", active: "Đang trao đổi dữ liệu thật", paused: "Tạm dừng", revoked: "Đã thu hồi xác nhận" };
  const liveAction = async (op, body) => { try { await api(`/api/integrations/aiva/live/${op}/`, { method: "POST", body }); toast("Đã cập nhật."); viewSettingsAIVA(); } catch (e) { toast(e.message, "error"); } };
  const levelChip = { ok: ["Đạt", "ok"], warn: ["Chú ý", "warn"], fail: ["Chưa đạt", "danger"] };
  const checks = lv.review.checks.map((c) => h("li", { class: "check-item" }, chip(levelChip[c.level][0], levelChip[c.level][1]), h("span", { class: "small", text: c.message + (c.count != null ? ` (${c.count})` : "") })));
  const parts = [h("h2", { text: "Kết nối dữ liệu thật (live)" }),
    h("div", { class: "banner " + (lv.live_exchange ? "danger" : "info") }, lv.live_exchange ? "Đang trao đổi dữ liệu khách thật với AIVA/CRS." : "Chưa trao đổi dữ liệu thật."),
    h("dl", { class: "kv" },
      h("dt", { text: "Trạng thái" }), h("dd", { text: en ? stText[en.status] : "Chưa đăng ký" }),
      h("dt", { text: "Văn bản GĐ duyệt" }), h("dd", { text: (en && en.approval_ref) || "—" }),
      h("dt", { text: "Dừng toàn hệ thống" }), h("dd", { text: lv.global_paused ? "Đang dừng" : "Không" }),
      en && en.pause_reason ? h("dt", { text: "Lý do dừng" }) : null, en && en.pause_reason ? h("dd", { text: en.pause_reason }) : null)];
  if (can("owner") && (!en || en.status === "revoked")) {
    const box = h("input", { type: "checkbox", id: "live-ack" });
    parts.push(h("p", { class: "small", text: lv.acknowledgement_text }),
      h("label", { class: "check-item ack", for: "live-ack" }, box, h("span", { text: "Tôi đã đọc và đồng ý" })),
      h("button", { class: "btn primary block", text: "Xác nhận đồng ý", onclick: () => { if (!box.checked) return toast("Hãy đánh dấu đã đọc.", "error"); liveAction("acknowledge", { confirm: true }); } }));
  }
  if (en && en.status === "active") {
    parts.push(h("button", { class: "btn danger block", text: "Tạm dừng kết nối live", onclick: async () => { const reason = await askText("Lý do tạm dừng?"); if (reason) liveAction("pause", { reason }); } }));
  }
  if (can("owner") && en && en.status !== "revoked") {
    parts.push(h("button", { class: "btn ghost block", text: "Thu hồi xác nhận (xóa sự kiện chưa gửi)", onclick: async () => { if (await askConfirm("Thu hồi xác nhận? Sự kiện thật chưa gửi sẽ bị hủy.")) liveAction("revoke", { reason: "Chủ tài khoản thu hồi trong app" }); } }));
  }
  parts.push(h("h3", { text: "Rà soát trước khi live " + (lv.review.passed ? "— đạt" : "— chưa đạt") }), h("ul", { class: "stack plain" }, checks),
    h("p", { class: "muted small", text: "Kích hoạt và mở lại sau khi dừng do bộ phận vận hành thực hiện sau khi rà soát đạt và có văn bản Giám đốc phê duyệt." }));
  return h("div", { class: "card" }, ...parts);
}

async function viewSettingsAIVA() {
  current = { live: (ev) => { if (ev.type === "aiva.outbox_dead") viewSettingsAIVA(); } };
  await page("Tích hợp AIVA", async () => {
    const [st, outbox, logs, lv] = await Promise.all([api("/api/integrations/aiva/status/"), api("/api/integrations/aiva/outbox/?page_size=20"), api("/api/integrations/aiva/exchanges/?page_size=20"), can("admin") ? api("/api/integrations/aiva/live/") : Promise.resolve(null)]);
    const modeText = { off: "Tắt — không trao đổi dữ liệu", sandbox: "Sandbox — chỉ dữ liệu demo", live: "Live — dữ liệu thật" }[st.mode];
    const rows = outbox.results.map((o) => h("tr", {},
      h("td", { text: o.event_type }), h("td", {}, chip(label("outbox", o.status), { sent: "ok", dead: "danger", failed: "warn" }[o.status] || "")),
      h("td", { text: String(o.attempts) }), h("td", { text: fmtTime(o.created_at) }),
      h("td", {}, can("admin") && (o.status === "dead" || o.status === "failed") ? h("button", { class: "btn small", onclick: async () => { try { await api(`/api/integrations/aiva/outbox/${o.id}/retry/`, { method: "POST" }); toast("Đã xếp lại để gửi."); viewSettingsAIVA(); } catch (e) { toast(e.message, "error"); } }, text: "Gửi lại" }) : null)));
    const logRows = logs.results.map((l) => h("tr", {},
      h("td", { text: l.direction === "inbound" ? "AIVA → Zalo AI" : "Zalo AI → AIVA" }), h("td", { text: l.event_type }),
      h("td", {}, chip(l.success ? "OK" : "Lỗi", l.success ? "ok" : "danger")), h("td", { class: "small", text: l.detail }), h("td", { text: fmtTime(l.created_at) })));
    return h("div", { class: "stack" },
      h("div", { class: "banner " + (st.mode === "off" ? "info" : st.mode === "sandbox" ? "warn" : "danger") }, h("strong", { text: "Chế độ: " }), modeText),
      h("div", { class: "card" }, h("dl", { class: "kv" },
        h("dt", { text: "Mã tenant bên CRS" }), h("dd", { text: st.tenant_ref || "Chưa đặt (cần để kết nối)" }),
        h("dt", { text: "Dữ liệu được gửi" }), h("dd", { text: st.allowed_data_origins.length ? st.allowed_data_origins.join(", ") : "không" }),
        h("dt", { text: "Kênh gửi" }), h("dd", { text: st.client === "mock" ? "Giả lập (chưa có AIVA)" : "HTTP ký HMAC" }),
        h("dt", { text: "Live đã duyệt" }), h("dd", { text: st.live_approved ? "Có" : "Chưa" })),
        h("div", { class: "row field" }, Object.entries(st.outbox).map(([k, v]) => chip(label("outbox", k) + ": " + v, k === "dead" && v ? "danger" : "")))),
      lv ? liveCard(lv) : null,
      h("div", { class: "card" }, h("h2", { text: "Sự kiện gửi AIVA gần đây" }), rows.length ? h("div", { class: "table-wrap" }, h("table", { class: "simple" }, h("thead", {}, h("tr", {}, ["Sự kiện", "Trạng thái", "Lần thử", "Lúc", ""].map((t) => h("th", { text: t })))), h("tbody", {}, rows))) : empty("Chưa có sự kiện.")),
      h("div", { class: "card" }, h("h2", { text: "Nhật ký trao đổi" }), logRows.length ? h("div", { class: "table-wrap" }, h("table", { class: "simple" }, h("thead", {}, h("tr", {}, ["Chiều", "Loại", "Kết quả", "Chi tiết", "Lúc"].map((t) => h("th", { text: t })))), h("tbody", {}, logRows))) : empty("Chưa có trao đổi.")),
      h("p", { class: "muted small", text: "Bật/tắt chế độ tích hợp bằng biến môi trường AIVA_INTEGRATION_MODE trên máy chủ. Chế độ live cần Giám đốc phê duyệt riêng." }));
  });
}
