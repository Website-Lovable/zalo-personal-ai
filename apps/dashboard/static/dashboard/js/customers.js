/* Trợ lý Zalo AI admin UI — V6.0 phase 3 "Khách hàng và giá trị": Khách để lại số (leads),
 * Nhóm liên hệ, Thư viện AI (ảnh + bài hát), Tìm kiếm toàn cục, thẻ "Giá trị tháng này".
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

Object.assign(L, {
  lead_status: { pending: "Chờ chuyển", sent: "Đã chuyển", failed: "Lỗi khi chuyển", held: "Giữ lại", saved: "Đã lưu" },
  lead_action: { created: "Tạo khách mới", updated: "Thêm ghi chú (khách cũ)" },
  design_kind: { card: "Thiệp", poem: "Ảnh kèm thơ", illustration: "Ảnh minh hoạ", banner: "Banner" },
  media_status: { pending: "Đang chuẩn bị", sent: "Đã gửi khách", failed: "Lỗi", blocked: "Bị chặn", over_limit: "Hết hạn mức ngày", dropped: "Không gửi" },
});
const LEAD_CHIP = { sent: "ok", failed: "danger", held: "warn", pending: "info", saved: "info" };
// Why a lead did not reach the customer-management software, in words the owner understands.
function leadReason(err) {
  if (!err) return "";
  if (err === "crs_disabled") return "Chưa nối phần mềm quản lý khách cho tài khoản này.";
  if (err.startsWith("test_mode")) return "Phần mềm quản lý khách đang ở chế độ chạy thử: khách thật được giữ lại, chưa chuyển đi.";
  if (err === "demo_lead_in_live_crs") return "Khách demo không được chuyển vào phần mềm quản lý khách thật.";
  return "Lỗi: " + err;
}
const telHref = (phone) => "tel:" + String(phone || "").replace(/[^\d+]/g, "");

// Fetch a protected file (JWT header) and return a blob: URL for <img>/<audio>/download.
async function apiBlobUrl(path, retried = false) {
  if (!state.access && state.refresh) await refreshAccess();
  const res = await fetch(path, { headers: state.access ? { Authorization: "Bearer " + state.access } : {} });
  if (res.status === 401 && !retried && (await refreshAccess())) return apiBlobUrl(path, true);
  if (!res.ok) throw new ApiError(res.status, null);
  return URL.createObjectURL(await res.blob());
}

// --- Khách để lại số (leads) ----------------------------------------------------------
const LEAD_TABS = [["all", "Tất cả"], ["call_now", "📞 Gọi ngay"], ["saved", "Đã lưu"], ["sent", "Đã chuyển"], ["pending", "Chờ chuyển"], ["failed", "Lỗi"], ["held", "Giữ lại"]];
let leadQuery = "";
let leadCrsOn = false; // a CRS is connected for this tenant (set by the list page)
async function viewLeads(tabParam) {
  const tab = LEAD_TABS.some(([k]) => k === tabParam) ? tabParam : "all";
  current = { live: () => viewLeads(tab) };
  await page("Khách để lại số", async () => {
    const counts = await api("/api/leads/counts/");
    leadCrsOn = !!counts.crs_connected;
    // Without a CRS the push tabs only show when there is something in them.
    const shown = LEAD_TABS.filter(([k]) => k === "all" || k === "call_now" || leadCrsOn || counts[k]);
    const tabs = h("div", { class: "tabs", role: "group", "aria-label": "Lọc khách" },
      shown.map(([k, t]) => {
        const n = counts[k] || 0;
        return h("button", { type: "button", class: "btn small" + (k === "failed" && n ? " has-count" : ""), "aria-pressed": String(k === tab),
          onclick: () => { location.hash = "#/leads" + (k === "all" ? "" : "?tab=" + k); }, text: `${t} (${fmtNum(n)})` });
      }));
    const filter = tab === "all" ? "" : tab === "call_now" ? "call_now=true" : "status=" + tab;
    const list = await searchableList({
      placeholder: "Tìm theo số điện thoại, tên, công ty, nhu cầu…", query: () => leadQuery, setQuery: (q) => { leadQuery = q; },
      url: (q) => "/api/leads/?" + [filter, q ? "search=" + encodeURIComponent(q) : ""].filter(Boolean).join("&"),
      row: leadRow,
      emptyText: (q) => (q ? "Không tìm thấy khách nào khớp." : counts.all ? "Không có khách nào ở mục này." : "Chưa có khách nào để lại số điện thoại. Khi khách nhắn số điện thoại cho trợ lý, khách sẽ hiện ở đây."),
    });
    const actions = can("admin") ? h("div", { class: "row wrap" },
      h("a", { class: "btn small", href: "#/settings/leads", text: "Cài đặt chuyển khách (email, CRS, API)" }),
      h("button", { type: "button", class: "btn small ghost", text: "Tìm số trong tin cũ", onclick: async (ev) => {
        ev.target.disabled = true;
        try {
          const r = await api("/api/leads/backfill/", { method: "POST" });
          toast(r.added ? "Đã thêm " + r.added + " khách từ tin nhắn cũ." : "Không có số nào mới trong 90 ngày qua.");
          refreshPage();
        } catch (e) { toast(e.message, "error"); ev.target.disabled = false; }
      } })) : null;
    return h("div", { class: "stack" },
      h("p", { class: "muted small", text: "Khách nhắn số điện thoại cho trợ lý được lưu ở đây" + (leadCrsOn ? " và chuyển sang phần mềm quản lý khách của bạn" : "") + ". Bấm vào khách để xem chi tiết và gọi." }),
      actions, tabs, list);
  });
}

function leadRow(lead) {
  const name = lead.full_name || lead.contact_name || "Khách chưa rõ tên";
  const need = [lead.need_group, lead.problem].filter(Boolean).join(" · ");
  const details = h("details", { class: "card list-item lead" },
    h("summary", {},
      h("div", { class: "row" },
        h("strong", { class: "grow ellipsis", text: name }),
        lead.call_now ? chip("📞 Gọi ngay", "danger") : null,
        chip(label("lead_status", lead.status), LEAD_CHIP[lead.status]), originChip(lead.data_origin)),
      h("div", { class: "row small" },
        h("span", { class: "mono", text: lead.phone }),
        h("span", { class: "grow muted ellipsis", text: need }),
        h("span", { class: "muted nowrap", text: fmtTime(lead.captured_at) })),
      lead.channel_identity && nickText(lead.channel_identity)
        ? h("div", { class: "row small muted nick-line" }, h("span", { class: "ellipsis", text: "Qua nick: " + nickText(lead.channel_identity) }), roleChip(lead.channel_identity)) : null));
  details.addEventListener("toggle", () => {
    if (!details.open || details.dataset.filled) return;
    details.dataset.filled = "1";
    details.append(leadDetail(lead));
  }, { once: false });
  return details;
}

function leadDetail(lead) {
  const kv = [["Công ty", lead.company], ["Vai trò", lead.role], ["Lĩnh vực", lead.field], ["Quy mô", lead.scale],
    ["Vấn đề", lead.problem], ["Tóm tắt", lead.summary], ["Nguồn", lead.source],
    ["Phần mềm quản lý khách", lead.status === "saved" ? "" : lead.status === "sent" ? label("lead_action", lead.action) + (lead.crs_lead_id ? " · mã " + lead.crs_lead_id : "") : leadReason(lead.last_error) || label("lead_status", lead.status)],
    ["Báo chủ", lead.notify_status]].filter(([, v]) => v);
  const actions = h("div", { class: "row wrap" },
    h("a", { class: "btn small primary", href: telHref(lead.phone), text: "Gọi " + lead.phone }),
    lead.conversation ? h("a", { class: "btn small", href: "#/conversations/" + lead.conversation, text: "Mở hội thoại" }) : null,
    h("button", { type: "button", class: "btn small ghost", text: "Chép số", onclick: async () => {
      try { await navigator.clipboard.writeText(lead.phone); toast("Đã chép " + lead.phone); } catch (e) { toast("Không chép được, hãy chọn số và chép tay.", "error"); }
    } }),
    can("admin") && (lead.status === "failed" || lead.status === "held" || (lead.status === "saved" && leadCrsOn))
      ? h("button", { type: "button", class: "btn small", text: "Chuyển lại", onclick: async (ev) => {
        ev.target.disabled = true;
        try { await api(`/api/leads/${lead.id}/retry/`, { method: "POST" }); toast("Đã đưa vào hàng chờ chuyển."); refreshPage(); }
        catch (e) { toast(e.message, "error"); ev.target.disabled = false; }
      } }) : null);
  return h("div", { class: "stack-tight lead-detail" },
    h("dl", { class: "kv" }, kv.flatMap(([k, v]) => [h("dt", { text: k }), h("dd", { text: v })])), actions);
}

// --- Nhóm liên hệ ----------------------------------------------------------------------
let contactGroupQuery = "";
async function contactGroupsList() {
  const create = can("admin") ? h("button", { type: "button", class: "btn primary", text: "+ Tạo nhóm", onclick: async () => {
    const name = await askText("Tên nhóm liên hệ mới (ví dụ: Học viên khóa AI tháng 12):", "", { okText: "Tạo nhóm" });
    if (!name || !name.trim()) return;
    try { const g = await api("/api/contact-groups/", { method: "POST", body: { name: name.trim() } }); location.hash = "#/contact-groups/" + g.id; }
    catch (e) { toast(e.message, "error"); }
  } }) : null;
  const list = await searchableList({
    placeholder: "Tìm nhóm theo tên…", query: () => contactGroupQuery, setQuery: (q) => { contactGroupQuery = q; },
    url: (q) => "/api/contact-groups/" + (q ? "?search=" + encodeURIComponent(q) : ""),
    row: (g) => h("a", { class: "card list-item", href: "#/contact-groups/" + g.id },
      h("div", { class: "row" }, h("strong", { class: "grow ellipsis", text: g.name }), chip(fmtNum(g.member_count) + " người"), originChip(g.data_origin)),
      h("div", { class: "small muted", text: "Mặc định: " + label("group_permission", g.default_permission) })),
    emptyText: (q) => (q ? "Không tìm thấy nhóm." : "Chưa có nhóm liên hệ. Nhóm giúp đặt chung cách AI trả lời cho nhiều người (ví dụ: Gia đình → không tự trả lời)."),
  });
  return h("div", { class: "stack" }, h("div", { class: "row spread" }, h("p", { class: "muted small grow", text: "Gom liên hệ thành nhóm để đặt chung quyền trả lời của AI." }), create), list);
}

async function viewContactGroup(id) {
  current = null;
  await page("Nhóm liên hệ", async () => {
    const g = await api(`/api/contact-groups/${id}/`);
    const admin = can("admin");
    const name = h("input", { id: "group_name", value: g.name, disabled: !admin || null });
    const perm = select("default_permission", L.group_permission, g.default_permission, { disabled: !admin || null });
    const save = admin ? h("button", { type: "button", class: "btn primary", text: "Lưu", onclick: async () => {
      try { await api(`/api/contact-groups/${id}/`, { method: "PATCH", body: { name: name.value.trim(), default_permission: perm.value } }); toast("Đã lưu."); state.dirty = false; }
      catch (e) { toast(e.message, "error"); }
    } }) : null;
    const del = admin ? h("button", { type: "button", class: "btn danger-text", text: "Xóa nhóm", onclick: async () => {
      if (!await askConfirm(`Xóa nhóm "${g.name}"?\n\nLiên hệ trong nhóm vẫn giữ nguyên, chỉ bỏ nhóm.`)) return;
      try { await api(`/api/contact-groups/${id}/`, { method: "DELETE" }); toast("Đã xóa nhóm."); location.hash = "#/contacts?tab=groups"; }
      catch (e) { toast(e.message, "error"); }
    } }) : null;

    const members = h("div", { class: "stack" });
    const change = async (body) => {
      try { await api(`/api/contact-groups/${id}/members/`, { method: "POST", body }); await loadMembers(); toast(body.add ? "Đã thêm vào nhóm." : "Đã bỏ khỏi nhóm."); }
      catch (e) { toast(e.message, "error"); }
    };
    const memberRow = (c) => h("div", { class: "row card flat" },
      h("a", { class: "grow ellipsis", href: "#/contacts/" + c.id, text: c.display_name }),
      admin ? h("button", { type: "button", class: "btn small ghost", text: "Bỏ khỏi nhóm", onclick: () => change({ remove: [c.id] }) }) : null);
    const loadMembers = async () => {
      const data = await api(`/api/contact-groups/${id}/members/`);
      const box = h("div", { class: "list" }, data.results.map(memberRow));
      members.replaceChildren(h("h2", { text: `Thành viên (${fmtNum(data.count !== undefined ? data.count : data.results.length)})` }),
        data.results.length ? box : empty("Nhóm chưa có ai. Tìm liên hệ ở ô bên dưới để thêm."), moreButton(box, data.next, memberRow) || "");
    };
    await loadMembers();

    let adder = null;
    if (admin) {
      const q = h("input", { type: "search", placeholder: "Tìm liên hệ để thêm vào nhóm…", "aria-label": "Tìm liên hệ để thêm" });
      const results = h("div", { class: "list" });
      q.addEventListener("input", debounce(async () => {
        const term = q.value.trim();
        if (term.length < 2) { results.replaceChildren(); return; }
        try {
          const data = await api("/api/contacts/?search=" + encodeURIComponent(term));
          results.replaceChildren(...(data.results.length ? data.results.slice(0, 10).map((c) => h("div", { class: "row card flat" },
            h("span", { class: "grow ellipsis", text: c.display_name }),
            h("button", { type: "button", class: "btn small", text: "+ Thêm", onclick: () => change({ add: [c.id] }) }))) : [empty("Không tìm thấy liên hệ.")]));
        } catch (e) { results.replaceChildren(errorBox(e)); }
      }, 300));
      adder = h("div", { class: "card stack" }, h("h2", { text: "Thêm người vào nhóm" }), q, results);
    }
    return h("div", { class: "stack" },
      h("a", { class: "small", href: "#/contacts?tab=groups", text: "‹ Tất cả nhóm" }),
      h("div", { class: "card stack" },
        field("Tên nhóm", name),
        field("AI trả lời người trong nhóm thế nào", perm),
        h("p", { class: "muted small", text: "Áp dụng khi liên hệ không có quy tắc riêng. Một người ở nhiều nhóm thì lấy mức thận trọng nhất." }),
        admin ? h("div", { class: "row spread" }, del, save) : h("p", { class: "muted small", text: "Bạn chỉ có quyền xem." })),
      adder, h("div", { class: "card" }, members));
  });
}

// --- Thư viện AI: ảnh + bài hát ----------------------------------------------------------
let libraryQuery = "";
async function viewLibrary(tabParam) {
  const tab = tabParam === "songs" ? "songs" : "images";
  current = null;
  await page("Thư viện AI", async () => {
    const tabs = h("div", { class: "tabs", role: "group", "aria-label": "Loại" },
      [["images", "🖼 Ảnh AI thiết kế"], ["songs", "🎵 Bài hát AI sáng tác"]].map(([k, t]) =>
        h("button", { type: "button", class: "btn small", "aria-pressed": String(k === tab), onclick: () => { location.hash = "#/library" + (k === "songs" ? "?tab=songs" : ""); }, text: t })));
    const list = await searchableList({
      placeholder: tab === "songs" ? "Tìm theo tên bài, lời, tên khách…" : "Tìm theo tiêu đề, chữ trên ảnh, tên khách…",
      query: () => libraryQuery, setQuery: (q) => { libraryQuery = q; },
      url: (q) => "/api/library/" + tab + "/" + (q ? "?search=" + encodeURIComponent(q) : ""),
      row: tab === "songs" ? songRow : imageRow,
      emptyText: (q) => (q ? "Không tìm thấy." : tab === "songs" ? "Chưa có bài hát nào. Khi khách nhờ trợ lý sáng tác bài hát, bài hát sẽ hiện ở đây." : "Chưa có ảnh nào. Khi trợ lý thiết kế thiệp, poster hay ảnh kèm thơ cho khách, ảnh sẽ hiện ở đây."),
    });
    // Image lists are a grid of tiles rather than rows.
    if (tab === "images") list.querySelectorAll(".list").forEach((el) => el.classList.add("tile-grid"));
    return h("div", { class: "stack" },
      h("p", { class: "muted small", text: "Ảnh và bài hát trợ lý đã làm cho khách. Bấm vào mục để xem, nghe hoặc tải về." }), tabs, list);
  });
}

const thumbObserver = "IntersectionObserver" in window ? new IntersectionObserver((entries) => {
  for (const en of entries) if (en.isIntersecting) { thumbObserver.unobserve(en.target); loadThumb(en.target); }
}, { rootMargin: "200px" }) : null;
async function loadThumb(img) {
  try { img.src = await apiBlobUrl(img.dataset.src); } catch (e) { img.replaceWith(h("div", { class: "thumb-missing", text: "Không tải được ảnh" })); }
}

function imageRow(it) {
  const pic = it.has_image ? h("img", { class: "thumb", alt: it.title || label("design_kind", it.kind), "data-src": `/api/library/images/${it.id}/file/` })
    : h("div", { class: "thumb-missing", text: it.status === "sent" ? "Ảnh tạo trước khi có thư viện, không còn bản lưu" : label("media_status", it.status) });
  if (it.has_image) { if (thumbObserver) thumbObserver.observe(pic); else loadThumb(pic); }
  const tile = h("button", { type: "button", class: "card tile", "aria-label": "Xem ảnh " + (it.title || "") },
    pic,
    h("div", { class: "row small" }, h("strong", { class: "grow ellipsis", text: it.title || label("design_kind", it.kind) }), chip(label("media_status", it.status), it.status === "sent" ? "ok" : it.status === "failed" ? "danger" : "")),
    h("div", { class: "small muted ellipsis", text: (it.contact_name || "—") + " · " + fmtTime(it.created_at) }));
  tile.addEventListener("click", () => openDialog((close) => {
    const big = it.has_image ? h("img", { class: "full-image", alt: it.title || "" }) : null;
    if (big) apiBlobUrl(`/api/library/images/${it.id}/file/`).then((u) => { big.src = u; dl.href = u; dl.classList.remove("hidden"); }).catch(() => {});
    const dl = h("a", { class: "btn small hidden", download: `anh-ai-${it.id}.jpg`, text: "Tải ảnh" });
    return { body: h("div", { class: "stack" },
      h("p", { class: "dialog-title", text: it.title || label("design_kind", it.kind) }), big,
      it.text ? h("p", { class: "prewrap small", text: it.text }) : null,
      h("p", { class: "muted small", text: label("design_kind", it.kind) + " · gửi cho " + (it.contact_name || "—") + " · " + fmtTime(it.created_at) + (it.error ? " · " + it.error : "") }),
      h("div", { class: "row dialog-actions" },
        it.conversation ? h("a", { class: "btn small", href: "#/conversations/" + it.conversation, text: "Mở hội thoại", onclick: () => close(null) }) : null,
        dl, h("button", { type: "button", class: "btn small ghost", text: "Đóng", onclick: () => close(null) }))) };
  }));
  return tile;
}

function songRow(it) {
  const player = h("div", { class: "stack-tight" });
  if (it.has_audio) {
    player.append(h("button", { type: "button", class: "btn small", text: "▶ Nghe bài hát", onclick: async (ev) => {
      ev.target.disabled = true;
      try {
        const u = await apiBlobUrl(`/api/library/songs/${it.id}/file/`);
        player.replaceChildren(h("audio", { controls: true, src: u }), h("a", { class: "btn small ghost", href: u, download: `bai-hat-ai-${it.id}.mp3`, text: "Tải mp3" }));
        player.querySelector("audio").play().catch(() => {});
      } catch (e) { toast("Không tải được bài hát.", "error"); ev.target.disabled = false; }
    } }));
  } else {
    player.append(h("p", { class: "muted small", text: "Chưa có bản thu (chỉ có lời). Bản thu cần bật dịch vụ nhạc." }));
  }
  return h("details", { class: "card list-item" },
    h("summary", {},
      h("div", { class: "row" }, h("strong", { class: "grow ellipsis", text: "🎵 " + (it.title || "Bài hát") }), chip(label("media_status", it.status), it.status === "sent" ? "ok" : it.status === "failed" ? "danger" : "")),
      h("div", { class: "small muted ellipsis", text: (it.contact_name || "—") + " · " + fmtTime(it.created_at) + (it.style ? " · " + it.style : "") })),
    h("div", { class: "stack-tight" }, player,
      it.lyrics ? h("p", { class: "prewrap small", text: it.lyrics }) : null,
      it.conversation ? h("a", { class: "small", href: "#/conversations/" + it.conversation, text: "Mở hội thoại ›" }) : null));
}

// --- Tìm kiếm toàn cục -------------------------------------------------------------------
let globalQuery = "";
async function viewSearch() {
  current = null;
  const input = h("input", { type: "search", id: "global-search", placeholder: "Tìm tên, số điện thoại, nội dung tin nhắn, nhóm…", value: globalQuery, "aria-label": "Tìm kiếm toàn hệ thống", autocomplete: "off" });
  const results = h("div", { class: "stack" });
  let seq = 0;
  const section = (title, items, row, href) => (items.length ? h("div", { class: "card" },
    h("div", { class: "row spread" }, h("h2", { text: `${title} (${items.length})` }), href ? h("a", { class: "small", href, text: "Xem tất cả ›" }) : null),
    h("div", { class: "list" }, items.map(row))) : null);
  const load = async () => {
    const q = input.value.trim();
    globalQuery = input.value;
    if (q.length < 2) { results.replaceChildren(empty("Gõ ít nhất 2 ký tự. Có thể tìm theo tên khách, số điện thoại (một phần cũng được), câu trong tin nhắn, tên nhóm.")); return; }
    const mine = ++seq;
    let d;
    try { d = await api("/api/search/?q=" + encodeURIComponent(q)); } catch (e) { if (mine === seq) results.replaceChildren(errorBox(e)); return; }
    if (mine !== seq) return;
    const parts = [
      section("Liên hệ", d.contacts, (c) => h("a", { class: "row list-item", href: "#/contacts/" + c.id }, h("span", { class: "grow ellipsis", text: c.name }), chip(label("relationship", c.relationship))), "#/contacts"),
      section("Khách để lại số", d.leads, (l) => h("a", { class: "row list-item", href: l.conversation ? "#/conversations/" + l.conversation : "#/leads" },
        h("span", { class: "mono", text: l.phone }), h("span", { class: "grow ellipsis", text: [l.name, l.need].filter(Boolean).join(" · ") }), chip(label("lead_status", l.status), LEAD_CHIP[l.status])), "#/leads"),
      section("Tin nhắn", d.messages, (m) => h("a", { class: "list-item stack-tight", href: "#/conversations/" + m.conversation },
        h("div", { class: "row small" }, h("strong", { class: "grow ellipsis", text: m.contact }), h("span", { class: "muted", text: (m.direction === "inbound" ? "Khách · " : "Đã gửi · ") + fmtTime(m.at) })),
        highlight(m.snippet, q))),
      section("Nhóm", d.groups, (g) => h("a", { class: "row list-item", href: g.href }, h("span", { class: "grow ellipsis", text: g.name }), chip(g.kind === "zalo_group" ? "Nhóm Zalo" : "Nhóm liên hệ"))),
    ].filter(Boolean);
    results.replaceChildren(...(parts.length ? parts : [empty(`Không tìm thấy gì cho “${q}”.`)]));
  };
  input.addEventListener("input", debounce(load, 300));
  mount(shell("Tìm kiếm", h("div", { class: "stack" }, input, results)));
  input.focus();
  await load();
}
// The matched words in bold, built with text nodes only (no innerHTML).
function highlight(text, q) {
  const p = h("p", { class: "small snippet" });
  const lower = text.toLowerCase(), ql = q.toLowerCase();
  let i = 0;
  for (let j = lower.indexOf(ql); j >= 0 && ql; j = lower.indexOf(ql, i)) {
    p.append(text.slice(i, j), h("mark", { text: text.slice(j, j + q.length) }));
    i = j + q.length;
  }
  p.append(text.slice(i));
  return p;
}
// "/" anywhere outside a text field opens the search page (like many web apps).
document.addEventListener("keydown", (e) => {
  if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || !state.me) return;
  const t = e.target;
  if (t && (t.isContentEditable || /^(input|textarea|select)$/i.test(t.tagName))) return;
  e.preventDefault();
  if (location.hash.startsWith("#/search")) { const el = document.getElementById("global-search"); if (el) el.focus(); } else location.hash = "#/search";
});

// --- "Giá trị tháng này" (home page card) ------------------------------------------------
function valueCard(stats) {
  const box = h("div", { class: "card value-card", "aria-busy": "true" }, h("h2", { text: "Giá trị tháng này" }), h("div", { class: "skeleton" }));
  api("/api/dashboard/value/").then((d) => box.replaceChildren(...valueBody(d, stats)), () => box.remove());
  return box;
}
function valueBody(d, stats) {
  const t = d.this_month, last = d.last_month;
  const delta = (k) => {
    if (!last[k] && !t[k]) return null;
    const diff = t[k] - last[k];
    return h("span", { class: "small " + (diff >= 0 ? "up" : "down"), text: (diff >= 0 ? "▲ " : "▼ ") + fmtNum(Math.abs(diff)) + " so với tháng trước" });
  };
  const hours = Math.floor(t.minutes_saved / 60), mins = t.minutes_saved % 60;
  const saved = hours ? `${hours} giờ ${mins} phút` : `${mins} phút`;
  const tile = (value, text, key, href) => h(href ? "a" : "div", { class: "value-tile" + (href ? " list-item" : ""), href },
    h("div", { class: "value", text: typeof value === "string" ? value : fmtNum(value) }), h("div", { class: "label", text }), key ? delta(key) : null);
  const items = [
    tile(t.conversations_served, "khách được trả lời", "conversations_served", "#/conversations"),
    tile(t.ai_replies + t.approved_sent, "tin AI trả lời thay bạn", null, can("team_lead") ? "#/analytics" : null),
    tile(t.leads, "khách để lại số điện thoại", "leads", can("staff") ? "#/leads" : null),
    tile(saved, "thời gian ước tính tiết kiệm", null, null),
  ];
  const extra = [t.hot_leads ? `${t.hot_leads} khách nóng` : null, t.leads_in_crs ? `${t.leads_in_crs} khách đã chuyển sang phần mềm quản lý khách` : null,
    t.images_sent ? `${t.images_sent} ảnh AI thiết kế` : null, t.songs_sent ? `${t.songs_sent} bài hát` : null].filter(Boolean);
  const email = can("owner") ? h("label", { class: "row small check" },
    h("input", { type: "checkbox", checked: d.weekly_email || null, onchange: async (ev) => {
      try { await api("/api/dashboard/value/", { method: "PATCH", body: { weekly_email: ev.target.checked } }); toast(ev.target.checked ? "Sẽ gửi email báo cáo mỗi sáng thứ Hai." : "Đã tắt email báo cáo tuần."); }
      catch (e) { toast(e.message, "error"); ev.target.checked = !ev.target.checked; }
    } }), h("span", { text: "Email báo cáo tuần cho chủ tài khoản (sáng thứ Hai)" })) : null;
  // A wall of zeros told nobody why. Say what "nothing yet" means here, in one line.
  const nothingYet = !(t.conversations_served || t.ai_replies || t.approved_sent || t.leads);
  const demoOn = !!(stats || {}).show_demo;
  const body = nothingYet
    ? h("div", { class: "stack-tight", id: "value-empty" },
        h("p", { class: "small", text: "Tháng này trợ lý chưa trả lời khách thật nào, nên mọi con số còn là 0." }),
        h("p", { class: "muted small", text: demoOn
          ? "Thẻ này không tính dữ liệu demo, nên các trang khác có thể đang hiện số của khách demo trong khi thẻ này vẫn là 0."
          : "Khi có khách nhắn tới và trợ lý trả lời, các con số ở đây sẽ tự chạy." }),
        h("a", { class: "btn small ghost", href: "#/channels", text: "Kiểm tra kênh Zalo" }))
    : h("div", { class: "value-grid" }, items);
  return [
    h("div", { class: "row spread" }, h("h2", { text: "Giá trị tháng này" }), h("span", { class: "small muted", text: `${t.start.slice(8, 10)}/${t.start.slice(5, 7)} → hôm nay` })),
    body,
    extra.length ? h("p", { class: "small", text: "Thêm: " + extra.join(" · ") }) : null,
    h("p", { class: "small muted", id: "value-note", text: (demoOn
      ? "Chỉ tính dữ liệu thật, không gồm dữ liệu demo — kể cả khi bạn đang bật xem dữ liệu demo ở các trang khác. "
      : "Chỉ tính dữ liệu thật. ")
      + `Thời gian tiết kiệm là ước tính, giả định ${t.minutes_per_reply} phút cho mỗi tin trả lời.` }),
    email,
  ].filter(Boolean);
}
