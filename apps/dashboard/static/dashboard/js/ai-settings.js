/* Trợ lý Zalo AI admin UI — Trợ lý AI (V6.0 GĐ2 "Điều khiển AI"): 5 tabs (Hồ sơ, Giọng nói,
 * Kiến thức riêng, Kỹ năng AI, Thử AI), the "Vì sao?" dialog for AI messages and the
 * Operator page for one tenant's AI skill caps.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

const lines = (v) => (Array.isArray(v) ? v.join("\n") : "");
const toList = (v) => v.split("\n").map((x) => x.trim()).filter(Boolean);
const TONE_GROUPS = ["family", "friend", "colleague", "customer", "partner", "acquaintance", "unknown"];
const TONE_HINT = { family: "Ví dụ: ấm áp, gọi con là con, hay dặn dò", friend: "Ví dụ: thoải mái, hay đùa, xưng mình/cậu", colleague: "Ví dụ: ngắn gọn, đi thẳng việc", customer: "Ví dụ: lịch sự, xưng anh/em, tư vấn tận tình", partner: "Ví dụ: chuyên nghiệp, rõ ràng", acquaintance: "Ví dụ: thân thiện, lịch sự", unknown: "Ví dụ: lịch sự, hỏi xem cần giúp gì" };
const AI_TABS = [["profile", "Hồ sơ"], ["voice", "Giọng nói"], ["knowledge", "Kiến thức riêng"], ["skills", "Kỹ năng AI"], ["connect", "Kết nối AI riêng"], ["try", "Thử AI"]];
// "Sắp hỗ trợ" (chưa code, anh Sơn chốt 28/12/2026): hiện trong danh sách nhưng chặn bật.
const LLM_NOT_YET = ["gemini", "azure_openai", "copilot"];
const LLM_NEEDS_BASE_URL = ["openai_compatible"];
const SKILL_STATE = { on: ["Đang bật", "ok"], off: ["Đã tắt", ""], limit_reached: ["Hết hạn mức", "warn"], blocked: ["Bị khóa", "danger"], system_off: ["Máy chủ tắt", ""] };
const fmtMoney = (n) => fmtNum(n) + " đ";

// Saves one tab: runs the PATCH calls, shows the result, keeps the button usable.
function saveButton(text, run) {
  const btn = h("button", { class: "btn primary block", text });
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try { await run(); state.dirty = false; toast("Đã lưu."); } catch (e) { toast(e.message, "error"); }
    btn.disabled = false;
  });
  return btn;
}
const readOnly = (els) => els.forEach((el) => { el.disabled = true; });

async function viewSettingsAI(tab) {
  current = null;
  const active = AI_TABS.some(([k]) => k === tab) ? tab : "profile";
  const builders = { profile: aiTabProfile, voice: aiTabVoice, knowledge: aiTabKnowledge, skills: aiTabSkills, connect: aiTabConnect, try: aiTabTry };
  await page("Trợ lý AI", async () => {
    const tabs = h("div", { class: "tabs scroll-x", role: "tablist", "aria-label": "Phần cài đặt Trợ lý AI" },
      AI_TABS.map(([k, t]) => h("button", { class: "btn small", role: "tab", "data-tab": k, "aria-pressed": String(k === active), "aria-selected": String(k === active), text: t,
        onclick: () => { location.hash = "#/settings/ai" + (k === "profile" ? "" : "?tab=" + k); } })));
    return h("div", { class: "stack" }, tabs, await builders[active]());
  });
  // On a phone the later tabs sit off-screen: bring the open one into view.
  const on = document.querySelector(".tabs [data-tab][aria-pressed=true]");
  if (on && on.scrollIntoView) on.scrollIntoView({ block: "nearest", inline: "center" });
}

async function aiTabProfile() {
  const [profile, control] = await Promise.all([api("/api/ai/profile/"), api("/api/ai/control/")]);
  const f = {
    owner_name: h("input", { id: "owner_name", value: profile.owner_name || "", placeholder: "Ví dụ: Sơn" }),
    owner_gender: select("owner_gender", L.owner_gender, profile.owner_gender || ""),
    occupation: h("input", { id: "occupation", value: profile.occupation || "" }),
    expertise: h("textarea", { id: "expertise", value: lines(profile.expertise_areas) }),
    education: h("input", { id: "education", value: profile.education || "", placeholder: "Ví dụ: Thạc sĩ Quản trị kinh doanh" }),
    traits: h("textarea", { id: "personality_traits", value: lines(profile.personality_traits), placeholder: "Vui vẻ\nThẳng thắn\nQuan tâm gia đình" }),
    values: h("textarea", { id: "values_and_beliefs", value: profile.values_and_beliefs || "", placeholder: "Ví dụ: Giữ chữ tín, khách hàng là người nhà" }),
  };
  const c = {
    speak_as: select("speak_as", L.speak_as, control.speak_as || "owner"),
    assistant_name: h("input", { id: "assistant_name", value: control.assistant_name || "", placeholder: "Ví dụ: Trợ lý AI của Cô Ưng Quyên" }),
    group_owner_display: h("input", { id: "group_owner_display", value: control.group_owner_display || "", maxlength: 100, placeholder: "Ví dụ: Anh Sơn" }),
    group_owner_title: h("input", { id: "group_owner_title", value: control.group_owner_title || "", maxlength: 100, placeholder: "Ví dụ: GĐKD Học Viện AI" }),
    handoff: select("handoff_style", L.handoff_style, control.handoff_style || "natural"),
    disclose: h("input", { type: "checkbox", id: "disclose", checked: control.disclose_ai_when_asked ? true : null }),
  };
  if (!can("admin")) readOnly(Object.values(f));
  if (!can("owner")) readOnly(Object.values(c));
  return h("div", { class: "stack" },
    h("div", { class: "banner info" }, "Bộ não Zalo AI (trả lời tự nhiên, xưng hô, an toàn, khi nào chờ bạn duyệt) đã áp dụng sẵn. Ở đây bạn chỉ cho AI biết bạn là ai và AI nói với vai trò gì."),
    h("div", { class: "card" }, h("h2", { text: "Bạn là ai" }),
      field("Tên của bạn (AI dùng khi nhắc tới bạn với người nhắn)", f.owner_name),
      field("Giới tính (để AI xưng bố/mẹ, anh/chị cho đúng)", f.owner_gender),
      field("Nghề nghiệp / vai trò", f.occupation), field("Lĩnh vực chuyên môn (mỗi dòng một mục)", f.expertise),
      field("Học vấn", f.education), field("Tính cách (mỗi dòng một nét)", f.traits), field("Quan điểm, giá trị sống", f.values),
      can("admin") ? saveButton("Lưu hồ sơ", () => api("/api/ai/profile/", { method: "PATCH", body: { owner_name: f.owner_name.value.trim(), owner_gender: f.owner_gender.value, occupation: f.occupation.value, expertise_areas: toList(f.expertise.value), education: f.education.value.trim(), personality_traits: toList(f.traits.value), values_and_beliefs: f.values.value.trim() } })) : null),
    h("div", { class: "card stack" }, h("h2", { text: "Vai trò của AI" }),
      field("AI trả lời với vai trò", c.speak_as),
      field("Tên trợ lý (khi trả lời với vai trò trợ lý)", c.assistant_name),
      field("Trong nhóm Zalo, trợ lý gọi bạn là", c.group_owner_display),
      field("Chức danh của bạn trong nhóm Zalo", c.group_owner_title),
      h("p", { class: "muted small", text: "Hai ô trên chỉ dùng trong nhóm Zalo, không đổi cách xưng hô khi nhắn riêng. Nhóm nào đã đặt riêng thì giữ cài đặt của nhóm đó." }),
      field("Khi nào AI chuyển cho bạn duyệt", c.handoff),
      h("label", { class: "check", for: "disclose" }, c.disclose, "Khi khách hỏi thật lòng, trợ lý nói mình là trợ lý AI của bạn"),
      can("owner") ? saveButton("Lưu vai trò", () => api("/api/ai/control/", { method: "PATCH", body: { speak_as: c.speak_as.value, assistant_name: c.assistant_name.value.trim(), group_owner_display: c.group_owner_display.value.trim(), group_owner_title: c.group_owner_title.value.trim(), handoff_style: c.handoff.value, disclose_ai_when_asked: c.disclose.checked } }))
        : h("p", { class: "muted small", text: "Chỉ chủ tài khoản đổi được vai trò của AI." })));
}

async function aiTabVoice() {
  const style = await api("/api/ai/style/");
  const f = {
    formality: h("input", { id: "formality", type: "number", min: "1", max: "10", value: style.formality_level }),
    emoji: select("emoji_usage", L.emoji, style.emoji_usage),
    greeting: h("input", { id: "greeting", value: style.typical_greeting || "" }),
    farewell: h("input", { id: "farewell", value: style.typical_farewell || "" }),
    phrases: h("textarea", { id: "language_patterns", value: lines((style.language_patterns || {}).phrases), placeholder: "nhé\nok em\ncảm ơn em nhiều" }),
    samples: h("textarea", { id: "samples", value: lines(style.sample_messages), placeholder: "Mỗi dòng một tin bạn hay nhắn" }),
  };
  const tone = Object.fromEntries(TONE_GROUPS.map((k) => [k, h("input", { id: "tone_" + k, value: (style.tone_by_relationship || {})[k] || "", placeholder: TONE_HINT[k] })]));
  if (!can("admin")) readOnly([...Object.values(f), ...Object.values(tone)]);
  const save = () => api("/api/ai/style/", { method: "PATCH", body: {
    formality_level: Number(f.formality.value), emoji_usage: f.emoji.value, typical_greeting: f.greeting.value, typical_farewell: f.farewell.value,
    sample_messages: toList(f.samples.value), language_patterns: { ...(style.language_patterns || {}), phrases: toList(f.phrases.value) },
    tone_by_relationship: Object.fromEntries(Object.entries(tone).map(([k, el]) => [k, el.value.trim()]).filter(([, v]) => v)) } });
  return h("div", { class: "stack" },
    h("div", { class: "card" }, h("h2", { text: "Cách bạn nhắn tin" }),
      field("Mức trang trọng (1 thân mật – 10 trang trọng)", f.formality), field("Dùng emoji", f.emoji), field("Câu chào quen dùng", f.greeting),
      field("Câu kết quen dùng", f.farewell), field("Từ ngữ, cách nói hay dùng (mỗi dòng một mục)", f.phrases),
      field("Tin mẫu của bạn (mỗi dòng một tin)", f.samples)),
    h("div", { class: "card" }, h("h2", { text: "Giọng điệu với từng nhóm người" }),
      h("p", { class: "muted small", text: "Để trống nếu muốn AI tự nhận ra. AI dùng dòng đúng với mối quan hệ của người đang nhắn (sửa ở trang Liên hệ)." }),
      ...TONE_GROUPS.map((k) => field(L.relationship[k], tone[k]))),
    can("admin") ? saveButton("Lưu giọng nói", save) : h("p", { class: "muted small", text: "Bạn chỉ có quyền xem." }));
}

async function aiTabKnowledge() {
  const profile = await api("/api/ai/profile/");
  const knowledge = h("textarea", { id: "custom_knowledge", rows: 10, value: profile.custom_knowledge || "", placeholder: "Dịch vụ, khung giá, câu hỏi khách hay hỏi, địa chỉ văn phòng, lịch làm việc..." });
  const counter = h("p", { class: "muted small" });
  const count = () => { counter.textContent = fmtNum(knowledge.value.length) + " ký tự"; };
  knowledge.addEventListener("input", count); count();
  const url = h("input", { id: "knowledge_url", type: "url", value: profile.knowledge_url || "", placeholder: "Ví dụ: https://aitangtoc.com" });
  const avoid = h("textarea", { id: "topics_to_avoid", value: lines(profile.topics_to_avoid), placeholder: "Mỗi dòng một chủ đề" });
  if (!can("admin")) readOnly([knowledge, url, avoid]);
  const site = profile.knowledge_site_error ? h("div", { class: "banner warn small", text: "Chưa đọc được trang: " + profile.knowledge_site_error })
    : profile.knowledge_site_fetched_at ? h("p", { class: "muted small", text: "AI đã đọc trang lúc " + fmtTime(profile.knowledge_site_fetched_at) + " (" + fmtNum((profile.knowledge_site_text || "").length) + " ký tự). Tự đọc lại mỗi tuần." })
    : profile.knowledge_url ? h("p", { class: "muted small", text: "AI sẽ đọc trang trong ít phút sau khi lưu." }) : null;
  return h("div", { class: "stack" },
    h("div", { class: "banner info" }, "AI trả lời câu hỏi về bạn và tổ chức của bạn từ phần này trước, chỉ tra trên mạng khi ở đây không có. Giá và chính sách giá vẫn cần bạn duyệt."),
    h("div", { class: "card" }, h("h2", { text: "Kiến thức riêng" }), field("Điều AI cần biết", knowledge), counter),
    h("div", { class: "card" }, h("h2", { text: "Trang web của bạn" }), field("Địa chỉ trang (AI tự đọc mỗi tuần)", url), site),
    h("div", { class: "card" }, h("h2", { text: "Chủ đề AI không nói" }), field("Mỗi dòng một chủ đề", avoid)),
    can("admin") ? saveButton("Lưu kiến thức", () => api("/api/ai/profile/", { method: "PATCH", body: { custom_knowledge: knowledge.value, knowledge_url: url.value.trim(), topics_to_avoid: toList(avoid.value) } }))
      : h("p", { class: "muted small", text: "Bạn chỉ có quyền xem." }));
}

// One skill as a card: state, switch, monthly cap, usage and cost this month.
function skillCard(r, onChange, opts = {}) {
  const [stText, stKind] = SKILL_STATE[r.state] || [r.state, ""];
  // The VND figure is the platform's own supplier cost, not a bill for the renting customer,
  // who pays the flat plan price and nothing per use. So only the platform side sees money.
  const showCost = opts.operator || isPlatformStaff();
  const usage = "Tháng này: " + fmtNum(r.used_this_month) + " " + r.unit + (r.effective_limit !== null ? " / " + fmtNum(r.effective_limit) : "") +
    (showCost ? (r.unit_cost_vnd ? " · ước tính " + fmtMoney(r.cost_this_month_vnd) : " · miễn phí") : "");
  const parts = [
    h("div", { class: "row" }, h("strong", { class: "grow", text: r.name }), chip(stText, stKind)),
    h("div", { class: "muted small", text: r.description }),
    h("div", { class: "small", text: usage }),
    r.note ? h("div", { class: "muted small", text: r.note }) : null,
  ];
  if (opts.operator) {
    const cap = h("input", { type: "number", min: "0", id: "cap_" + r.skill, value: r.operator_cap ?? "", placeholder: "Không giới hạn", "aria-label": "Trần tháng cho " + r.name });
    const block = h("input", { type: "checkbox", id: "block_" + r.skill, checked: r.operator_disabled ? true : null });
    const save = h("button", { class: "btn small", text: "Lưu" });
    save.addEventListener("click", () => onChange({ skill: r.skill, operator_cap: cap.value === "" ? null : Number(cap.value), operator_disabled: block.checked }, save));
    parts.push(h("div", { class: "row" }, h("div", { class: "grow" }, field("Trần mỗi tháng (để trống = không giới hạn)", cap)), save),
      h("label", { class: "check", for: "block_" + r.skill }, block, "Khóa kỹ năng này cho tài khoản"),
      r.monthly_limit !== null ? h("div", { class: "muted small", text: "Tài khoản tự đặt: " + fmtNum(r.monthly_limit) + "/tháng" + (r.enabled ? "" : " · đang tự tắt") }) : null);
  } else {
    const locked = !can("owner") || !r.system_available || r.operator_disabled;
    const sw = h("input", { type: "checkbox", id: "skill_" + r.skill, checked: r.enabled ? true : null, disabled: locked ? true : null, "aria-label": "Bật " + r.name });
    sw.addEventListener("change", () => onChange({ skill: r.skill, enabled: sw.checked }, sw));
    const limit = h("input", { type: "number", min: "0", id: "limit_" + r.skill, value: r.monthly_limit ?? "", placeholder: r.operator_cap !== null ? "Tối đa " + r.operator_cap : "Không giới hạn", disabled: locked ? true : null, "aria-label": "Hạn mức tháng cho " + r.name });
    const save = h("button", { class: "btn small", text: "Lưu hạn mức", disabled: locked ? true : null });
    save.addEventListener("click", () => onChange({ skill: r.skill, monthly_limit: limit.value === "" ? null : Number(limit.value) }, save));
    parts.push(h("label", { class: "check", for: "skill_" + r.skill }, sw, r.enabled ? "Đang cho phép" : "Đang tắt"),
      h("div", { class: "row" }, h("div", { class: "grow" }, field("Hạn mức mỗi tháng (để trống = không giới hạn)", limit)), save));
  }
  return h("article", { class: "card stack skill-card", "data-skill": r.skill }, ...parts);
}

// Redraws only the card that changed (and the total), so edits typed in other cards stay.
function skillList(data, change, opts = {}) {
  const total = h("strong", { class: "skill-total", text: fmtMoney(data.total_cost_vnd) });
  const uses = h("strong", { class: "skill-total", text: fmtNum(skillUses(data)) + " lượt" });
  const list = h("div", { class: "list" });
  const onChange = async (body, el) => {
    el.disabled = true;
    let fresh;
    try { fresh = await change(body); } catch (e) { toast(e.message, "error"); el.disabled = false; return; }
    total.textContent = fmtMoney(fresh.total_cost_vnd);
    uses.textContent = fmtNum(skillUses(fresh)) + " lượt";
    const row = fresh.results.find((r) => r.skill === body.skill);
    const old = list.querySelector(`[data-skill="${body.skill}"]`);
    if (row && old) old.replaceWith(skillCard(row, onChange, opts));
    toast("Đã cập nhật kỹ năng.");
  };
  list.append(...data.results.map((r) => skillCard(r, onChange, opts)));
  return { total, uses, list };
}
const skillUses = (data) => (data.results || []).reduce((a, r) => a + (r.used_this_month || 0), 0);

async function aiTabSkills() {
  const data = await api("/api/ai/skills/");
  const staff = isPlatformStaff();
  const { total, uses, list } = skillList(data, (body) => api("/api/ai/skills/", { method: "PATCH", body }));
  await loadQuota();
  const tier = state.quota ? state.quota.tier_name : "";
  // One answer to "rốt cuộc tôi trả bao nhiêu": the monthly plan, nothing per use. The VND
  // estimate below is the platform's supplier cost and only the platform side sees it.
  const money = staff
    ? h("div", { class: "card row", id: "skill-cost" }, h("div", { class: "grow" }, h("strong", { text: "Chi phí nhà cung cấp, ước tính tháng " + data.month + " (chỉ quản trị nền tảng)" }), h("div", { class: "muted small", text: "Số lần dùng × đơn giá ước tính; hóa đơn thật của nhà cung cấp có thể khác. Khách thuê không trả khoản này." })), total)
    : h("div", { class: "card row", id: "skill-uses" }, h("div", { class: "grow" }, h("strong", { text: "Đã dùng trong tháng " + data.month }), h("div", { class: "muted small", text: "Hạn mức ở đây chỉ để bạn kiểm soát mức dùng. Dùng nhiều hay ít cũng không làm tăng số tiền phải trả." })), uses);
  return h("div", { class: "stack" },
    h("div", { class: "banner info" }, "Bật những kỹ năng bạn cần. Kỹ năng tắt hoặc hết hạn mức thì AI vẫn trả lời bằng chữ như bình thường."),
    staff ? null : h("div", { class: "card flat", id: "plan-is-the-bill" },
      h("p", { class: "small" }, h("strong", { text: "Bạn chỉ trả tiền gói hằng tháng" + (tier ? " (gói " + tier + ")" : "") + "." }), h("span", { text: " Mọi kỹ năng dưới đây đã nằm trong gói, không tính thêm theo lượt dùng." })),
      h("a", { class: "btn small ghost", href: "#/plan", text: "Xem gói và giá" })),
    money,
    data.results.length ? list : empty("Chưa có kỹ năng nào."),
    can("owner") ? null : h("p", { class: "muted small", text: "Chỉ chủ tài khoản bật/tắt và đặt hạn mức kỹ năng." }));
}

// "Kết nối AI riêng của khách" (28/12/2026): khách tự cắm khóa API của chính họ thay cho khóa
// chung của nền tảng. Lựa chọn kỹ thuật, KHÔNG đổi giá gói. Lượt lỗi (sai khóa/hết tiền) rơi về
// khóa chung và vẫn tính vào trần lượt AI của gói (xem Cài đặt › Gói và thanh toán).
async function aiTabConnect() {
  const cfg = await api("/api/ai/llm-config/");
  const owner = can("owner");
  const provider = select("llm_provider", L.llm_provider, cfg.provider || "anthropic", !owner ? { disabled: true } : null);
  const apiKey = h("input", { id: "llm_api_key", type: "password", placeholder: cfg.has_api_key ? "Đã lưu — để trống nếu không đổi" : "Dán khóa API tại đây", disabled: owner ? null : true });
  const baseUrl = h("input", { id: "llm_base_url", value: cfg.base_url || "", placeholder: "https://...", disabled: owner ? null : true });
  const modelName = h("input", { id: "llm_model_name", value: cfg.model_name || "", placeholder: "Ví dụ: gpt-5.1", disabled: owner ? null : true });
  const enabled = h("input", { type: "checkbox", id: "llm_enabled", checked: cfg.enabled ? true : null, disabled: owner ? null : true });
  const baseUrlField = field("Địa chỉ cổng (base_url)", baseUrl);
  const toggleBaseUrl = () => { baseUrlField.style.display = LLM_NEEDS_BASE_URL.includes(provider.value) ? "" : "none"; };
  provider.addEventListener("change", toggleBaseUrl);
  toggleBaseUrl();
  const result = h("div", { "aria-live": "polite" });
  const showResult = (r) => {
    if (r.ok) { result.replaceChildren(h("div", { class: "banner ok", text: "Kết nối thành công." })); return; }
    result.replaceChildren(h("div", { class: "banner danger", text: (L.llm_connect_error[r.kind] || L.llm_connect_error.other) + (r.detail ? ": " + r.detail : "") }));
  };
  const test = h("button", { class: "btn block", type: "button", text: "Kiểm tra kết nối" });
  test.addEventListener("click", async () => {
    if (!apiKey.value.trim()) return toast("Khóa không hiện lại khi đã lưu — hãy nhập lại khóa để kiểm tra.", "error");
    test.disabled = true;
    result.replaceChildren(loading());
    try {
      const r = await api("/api/ai/llm-config/test/", { method: "POST", body: { provider: provider.value, api_key: apiKey.value.trim(), base_url: baseUrl.value.trim(), model_name: modelName.value.trim() } });
      showResult(r);
    } catch (e) { result.replaceChildren(errorBox(e)); }
    test.disabled = false;
  });
  const save = saveButton("Lưu cài đặt", () => api("/api/ai/llm-config/", { method: "PATCH", body: { provider: provider.value, enabled: enabled.checked, base_url: baseUrl.value.trim(), model_name: modelName.value.trim(), ...(apiKey.value.trim() ? { api_key: apiKey.value.trim() } : {}) } }).then(() => viewSettingsAI("connect")));
  return h("div", { class: "stack" },
    h("div", { class: "banner info" }, "Mặc định trợ lý dùng khóa AI chung của nền tảng (đã nằm trong gói). Ở đây bạn có thể TỰ chọn dùng khóa API riêng của mình — lượt dùng khi đó tính tiền vào tài khoản nhà cung cấp của bạn, không đổi giá gói thuê."),
    h("div", { class: "card stack" }, h("h2", { text: "Khóa AI riêng của bạn" }),
      field("Nhà cung cấp", provider),
      h("p", { class: "muted small", text: "Lưu ý: cần khóa API thật từ trang nhà phát triển (console.anthropic.com / platform.openai.com / Google AI Studio...). Gói ChatGPT Plus, Claude Pro/Max KHÔNG dùng được ở đây — các gói đó tính tiền riêng với khóa API." }),
      pwField("Khóa API", apiKey),
      baseUrlField,
      field("Tên model (tuỳ chọn, để trống dùng mặc định)", modelName),
      h("label", { class: "check", for: "llm_enabled" }, enabled, "Dùng khóa này thay cho khóa chung của nền tảng"),
      h("p", { class: "muted small", text: "Nếu khóa riêng bị lỗi (hết tiền, sai khóa) khi đang trả lời khách thật, trợ lý tự rơi về khóa chung — lượt đó vẫn tính vào hạn mức lượt AI của gói bạn." }),
      owner ? h("div", { class: "row" }, test, save) : h("p", { class: "muted small", text: "Chỉ chủ tài khoản đổi được kết nối AI riêng." }),
      result));
}

async function aiTabTry() {
  if (!can("admin")) return h("div", { class: "banner info", text: "Cần quyền quản trị để thử AI." });
  const channels = (await api("/api/channels/")).results || [];
  if (!channels.length) return h("div", { class: "stack" }, empty("Cần kết nối ít nhất một kênh Zalo để thử AI."), h("a", { class: "btn primary", href: "#/channels/connect", text: "Kết nối kênh" }));
  const text = h("textarea", { id: "try_text", rows: 3, placeholder: "Gõ một tin như khách sẽ nhắn, ví dụ: Bên mình có khóa học AI cho doanh nghiệp không ạ?" });
  const channel = select("try_channel", Object.fromEntries(channels.map((c) => [String(c.id), c.name + " · " + label("channel_type", c.channel_type)])), String(channels[0].id));
  const relationship = select("try_relationship", L.relationship, "unknown");
  const name = h("input", { id: "try_name", placeholder: "Khách thử" });
  const out = h("div", { class: "stack", "aria-live": "polite" });
  const ask = h("button", { class: "btn primary block", text: "Hỏi thử" });
  const run = async () => {
    if (!text.value.trim()) return toast("Hãy gõ một tin nhắn thử.", "error");
    ask.disabled = true;
    out.replaceChildren(h("div", { class: "muted", text: "AI đang soạn…" }), loading());
    try {
      const r = await api("/api/ai/preview/", { method: "POST", body: { text: text.value.trim(), channel: Number(channel.value), relationship: relationship.value, contact_name: name.value.trim() } });
      const extras = [r.reaction ? "thả cảm xúc" : "", r.image ? "kèm ảnh thiết kế" : "", r.song ? "kèm bài hát" : ""].filter(Boolean);
      out.replaceChildren(h("div", { class: "card stack", id: "try_result" },
        h("div", { class: "row" }, h("strong", { class: "grow", text: "AI sẽ trả lời" }), chip(r.skip ? "Đang không trả lời" : r.decision_label, r.skip ? "warn" : r.action === "auto_reply" ? "ok" : "info")),
        h("div", { class: "messages try-preview" }, h("div", { class: "bubble in", text: text.value.trim() }), h("div", { class: "bubble out", text: r.draft || "(không nhắn chữ)" })),
        extras.length ? h("div", { class: "small", text: "Kèm theo: " + extras.join(", ") }) : null,
        r.reasons_text && r.reasons_text.length ? h("div", {}, h("div", { class: "muted small", text: "Vì sao:" }), h("ul", { class: "small" }, r.reasons_text.map((t) => h("li", { text: t })))) : null,
        h("p", { class: "muted small", text: "Thử nghiệm: không lưu, không gửi cho ai." + (r.model && isPlatformStaff() ? " Mô hình: " + r.model : "") })));
    } catch (e) { out.replaceChildren(errorBox(e)); }
    ask.disabled = false;
  };
  ask.addEventListener("click", run);
  text.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); run(); } });
  return h("div", { class: "stack" },
    h("div", { class: "card" }, h("h2", { text: "Thử hỏi AI" }),
      h("p", { class: "muted small", text: "Xem AI sẽ trả lời một khách mới thế nào với cài đặt hiện tại. Sửa hồ sơ, giọng nói hay kiến thức rồi thử lại để so sánh." }),
      field("Tin nhắn của khách", text), field("Kênh", channel), field("Khách là", relationship), field("Tên khách (tuỳ chọn)", name), ask),
    out);
}

// "Vì sao?" on an AI message in the inbox: what the AI decided and why.
async function showWhy(messageId) {
  let run;
  try { run = await api("/api/ai/runs/why/?message=" + messageId); }
  catch (e) { toast(e.status === 404 ? "Không có nhật ký AI cho tin này." : e.message, "error"); return; }
  await openDialog((close) => {
    const ok = h("button", { type: "button", class: "btn primary", text: "Đóng", onclick: () => close(true) });
    return { focus: ok, body: h("div", { class: "stack" },
      h("p", { class: "dialog-title", text: "Vì sao AI trả lời như vậy?" }),
      h("dl", { class: "kv" },
        h("dt", { text: "Kết quả" }), h("dd", { text: run.outcome_label }),
        h("dt", { text: "Quyết định" }), h("dd", { text: run.decision_label || "—" }),
        run.matched_rule_name ? h("dt", { text: "Quy tắc" }) : null, run.matched_rule_name ? h("dd", { text: run.matched_rule_name }) : null,
        run.confidence !== null ? h("dt", { text: "Độ chắc chắn" }) : null, run.confidence !== null ? h("dd", { text: Math.round(run.confidence * 100) + "%" }) : null,
        h("dt", { text: "Lúc" }), h("dd", { text: fmtTime(run.created_at) })),
      run.reasons_text.length ? h("ul", { class: "small why-reasons" }, run.reasons_text.map((t) => h("li", { text: t }))) : h("p", { class: "muted small", text: "Không có lý do đặc biệt." }),
      h("div", { class: "row dialog-actions" }, ok)) };
  });
}

// Operator Console › one tenant's AI skill caps (staff only).
async function viewOperatorSkills(id) {
  current = null;
  await page("Kỹ năng AI của tenant", async () => {
    const url = `/api/operator/tenants/${id}/skills/`;
    const data = await api(url);
    const { total, list } = skillList(data, (body) => api(url, { method: "PATCH", body }), { operator: true });
    return h("div", { class: "stack" },
      h("a", { class: "btn small ghost", href: "#/operator", text: "← Operator Console" }),
      h("p", { class: "muted small", text: "Trần ở đây là giới hạn trên cho tài khoản này; tài khoản tự đặt thấp hơn được. Biến .env trên máy chủ vẫn là trần cuối cùng cho mọi tài khoản." }),
      h("div", { class: "card row" }, h("strong", { class: "grow", text: data.tenant.name }), h("span", { text: "Chi phí nhà cung cấp ước tính tháng " + data.month + ": " }), total),
      list);
  });
}
