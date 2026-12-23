/* Trợ lý Zalo AI admin UI — Nhóm Zalo: group assistant switches and reply drafts.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

// Nhóm Zalo (Trợ lý nhóm học viên): bật/tắt nhóm, duyệt/gửi tin trả lời trong nhóm.
// Every reply card names its target group first (the owner manages many groups and must
// never guess where a message is going), and handled replies stay visible in their own
// tabs with when/who/how they were sent.
let groupQuery = "";
let groupDraftTab = "pending";
let groupDraftGroup = ""; // "" = mọi nhóm, otherwise the group id as a string
// Trang chia 2 mục để mỗi lần chỉ thấy một việc: "Tin chờ duyệt" (việc hằng ngày) và "Nhóm" (danh sách
// + công tắc; có thể hàng trăm nhóm nên mỗi nhóm chỉ một dòng, bấm mới mở chi tiết).
let groupMainTab = "drafts";
let groupStatusFilter = "";
const GROUP_MAIN_TABS = [["drafts", "Tin chờ duyệt"], ["groups", "Nhóm"]];
const GROUP_DRAFT_TABS = [["pending", "Chờ duyệt"], ["sent", "Đã gửi"], ["rejected", "Từ chối"], ["expired", "Hết hạn"]];
const groupLabel = (g) => g.name || "Nhóm " + g.zalo_group_id;
// 0 = không giới hạn (mặc định).
const limitText = (g) =>
  g.max_replies_per_hour || g.max_replies_per_day
    ? `tối đa ${g.max_replies_per_hour || "∞"} lần/giờ và ${g.max_replies_per_day || "∞"} lần/ngày`
    : "không giới hạn số lần trả lời";

async function viewGroups() {
  current = { live: (ev) => { if (ev.type === "group.updated" || ev.type === "group_draft.created" || ev.type === "group_draft.updated") viewGroups(); } };
  await page("Nhóm Zalo", async () => {
    const groupParam = groupDraftGroup ? "group=" + encodeURIComponent(groupDraftGroup) : "";
    const onDrafts = groupMainTab === "drafts";
    const [counts, drafts, groupsPage] = await Promise.all([
      api("/api/group-drafts/counts/" + (groupParam ? "?" + groupParam : "")),
      onDrafts ? api("/api/group-drafts/?status=" + groupDraftTab + (groupParam ? "&" + groupParam : "")) : null,
      api("/api/groups/?page_size=200"),
    ]);
    const allGroups = groupsPage.results;
    const byId = Object.fromEntries(allGroups.map((g) => [String(g.id), g]));
    if (groupDraftGroup && !byId[groupDraftGroup]) groupDraftGroup = ""; // group gone / other tenant
    const pending = allGroups.reduce((n, g) => n + (g.pending_drafts || 0), 0);
    const body = groupMainTab === "groups" ? await groupListSection(allGroups) : groupDraftSection(counts, drafts, allGroups, byId);
    return h("div", { class: "stack" }, groupOverview(allGroups), groupMainTabs(pending, groupsPage.count ?? allGroups.length), body);
  });
}

function groupMainTabs(pending, groupCount) {
  const labels = { drafts: `Tin chờ duyệt${pending ? ` (${fmtNum(pending)})` : ""}`, groups: `Nhóm (${fmtNum(groupCount)})` };
  return h("div", { class: "tabs", role: "group", "aria-label": "Mục của trang Nhóm Zalo" },
    GROUP_MAIN_TABS.map(([k]) => h("button", { class: "btn small", "aria-pressed": String(groupMainTab === k), onclick: () => { groupMainTab = k; viewGroups(); }, text: labels[k] })));
}

// Dải tóm tắt một dòng: biết ngay cái gì đang chạy, cái gì đang chờ.
function groupOverview(groups) {
  const active = groups.filter((g) => g.status === "active");
  const auto = active.filter((g) => g.auto_send);
  const pending = groups.reduce((n, g) => n + (g.pending_drafts || 0), 0);
  const heldInAuto = auto.filter((g) => g.pending_drafts).length;
  return h("div", { class: "stack-tight" },
    h("div", { class: "group-strip card" },
      stripStat(active.length, "đang chạy"),
      stripStat(auto.length, "tự động gửi"),
      stripStat(pending, "chờ duyệt", pending > 0)),
    heldInAuto ? h("div", { class: "banner warn small", text: `${heldInAuto} nhóm đang bật Tự động gửi nhưng vẫn có tin bị giữ lại chờ duyệt. Xem lý do trên từng tin ở mục Tin chờ duyệt.` }) : null);
}
const stripStat = (n, text, alert) => h("div", { class: "strip-stat" + (alert ? " alert" : "") }, h("strong", { text: fmtNum(n) }), h("span", { text }));

function groupDraftSection(counts, drafts, groups, byId) {
  const tabs = h("div", { class: "tabs", role: "group", "aria-label": "Lọc theo trạng thái" },
    GROUP_DRAFT_TABS.filter(([k]) => k !== "expired" || counts.expired || groupDraftTab === "expired").map(([k, t]) =>
      h("button", { class: "btn small", "aria-pressed": String(groupDraftTab === k), onclick: () => { groupDraftTab = k; viewGroups(); }, text: `${t} (${fmtNum(counts[k] || 0)})` })));
  const groupSelect = h("select", { "aria-label": "Lọc theo nhóm", class: "group-filter" },
    h("option", { value: "", text: "Tất cả nhóm" }),
    groups.map((g) => h("option", { value: String(g.id), selected: String(g.id) === groupDraftGroup ? true : null, text: groupLabel(g) + (g.pending_drafts ? ` (${g.pending_drafts} chờ)` : "") })));
  groupSelect.addEventListener("change", () => { groupDraftGroup = groupSelect.value; viewGroups(); });
  const filtered = groupDraftGroup && byId[groupDraftGroup];
  const emptyText = {
    pending: filtered ? `Nhóm “${groupLabel(filtered)}” không có tin nào chờ duyệt.` : "Không có tin nào chờ duyệt. Khi thành viên @ trợ lý hoặc trả lời tin của trợ lý, bản nháp sẽ hiện ở đây (nhóm bật Tự động gửi thì tin được gửi luôn và nằm ở tab Đã gửi).",
    sent: "Chưa có tin nào được gửi" + (filtered ? " vào nhóm này." : "."),
    rejected: "Chưa có tin nào bị từ chối.",
    expired: "Không có tin nào hết hạn.",
  }[groupDraftTab];
  const list = drafts.results.length ? h("div", { class: "list" }, drafts.results.map(groupDraftCard)) : empty(emptyText);
  return h("section", { class: "stack", id: "group-drafts" },
    h("div", { class: "row group-filters" }, h("div", { class: "grow" }, tabs), groupSelect),
    filtered ? h("div", { class: "row small" }, chip("Đang xem nhóm: " + groupLabel(filtered), "info"),
      h("button", { class: "btn small ghost", onclick: () => { groupDraftGroup = ""; viewGroups(); }, text: "Bỏ lọc" })) : null,
    list,
    drafts.results.length ? moreButton(list, drafts.next, groupDraftCard) : null);
}

const GROUP_STATUS_FILTERS = [["", "Tất cả"], ["active", "Đang chạy"], ["off", "Chưa bật"], ["paused", "Tạm dừng"], ["removed", "Bị mời ra"]];
async function groupListSection(allGroups) {
  const syncBtn = can("admin") ? h("button", { class: "btn small", onclick: syncGroups, text: "Đồng bộ nhóm" }) : null;
  const countOf = (st) => (st ? allGroups.filter((g) => g.status === st).length : allGroups.length);
  const filters = h("div", { class: "tabs", role: "group", "aria-label": "Lọc nhóm theo trạng thái" },
    GROUP_STATUS_FILTERS.filter(([k]) => k === "" || k === groupStatusFilter || countOf(k) > 0).map(([k, t]) =>
      h("button", { class: "btn small", "aria-pressed": String(groupStatusFilter === k), onclick: () => { groupStatusFilter = k; viewGroups(); }, text: `${t} (${fmtNum(countOf(k))})` })));
  const groupList = await searchableList({
    placeholder: "Tìm nhóm theo tên…", query: () => groupQuery, setQuery: (q) => { groupQuery = q; },
    url: (q) => "/api/groups/?" + [q ? "search=" + encodeURIComponent(q) : "", groupStatusFilter ? "status=" + groupStatusFilter : ""].filter(Boolean).join("&"),
    row: groupCard, emptyText: (q) => (q || groupStatusFilter ? "Không có nhóm nào khớp." : "Chưa có nhóm nào. Thêm trợ lý vào nhóm Zalo (tài khoản phụ), rồi bấm \"Đồng bộ nhóm\" để lấy danh sách, hoặc chờ có tin nhắn mới."),
  });
  return h("section", { class: "stack" },
    h("div", { class: "row" }, h("div", { class: "grow" }, filters), syncBtn),
    groupList);
}

// Jump to the reply list, filtered to one group.
function showGroupDrafts(g, tab) {
  groupDraftGroup = String(g.id);
  if (tab) groupDraftTab = tab;
  viewGroups().then(() => { const el = document.getElementById("group-drafts"); if (el) el.scrollIntoView({ behavior: "smooth", block: "start" }); });
}

async function syncGroups(ev) {
  const btn = ev && ev.currentTarget;
  if (btn) { btn.disabled = true; btn.textContent = "Đang đồng bộ…"; }
  try {
    const result = await api("/api/groups/sync/", { method: "POST" });
    // The API answers {groups, warnings}; older deploys answered a bare list.
    const groups = Array.isArray(result) ? result : result.groups;
    const warnings = (Array.isArray(result) ? [] : result.warnings) || [];
    toast(`Đã đồng bộ, tìm thấy ${groups.length} nhóm.`);
    // An account that could not be read must never be swallowed by a success toast.
    warnings.forEach((w) => toast("Không lấy được nhóm — " + w, "error"));
    viewGroups();
  } catch (e) {
    toast(e.message, "error");
    if (btn) { btn.disabled = false; btn.textContent = "Đồng bộ nhóm"; }
  }
}

// What the assistant does in this group right now, in plain words.
function groupModeText(g) {
  if (g.status === "removed") return "Trợ lý đã bị mời ra khỏi nhóm này, không đọc và không gửi gì.";
  if (g.status === "paused") return "Đang tạm dừng: trợ lý không đọc và không trả lời nhóm này.";
  if (g.status !== "active") return "Chưa bật: trợ lý không đọc tin của nhóm này.";
  return g.auto_send
    ? "Tự động gửi: khi được @ hoặc trích dẫn, trợ lý trả lời ngay, không chờ duyệt."
    : "Chờ duyệt: trợ lý soạn bản nháp, anh bấm Gửi thì tin mới vào nhóm.";
}

function groupCard(g) {
  const statusKind = { active: "ok", paused: "warn", removed: "danger", off: "" }[g.status] || "";
  const busy = (btn, on, text) => { btn.disabled = on; if (text) btn.textContent = text; };
  const toggle = async (ev) => {
    const btn = ev.currentTarget;
    const turningOn = g.status !== "active";
    if (turningOn && !await askConfirm(`Bật trợ lý cho nhóm “${groupLabel(g)}”?\n\nTrợ lý sẽ đọc tin trong nhóm và soạn trả lời khi được nhắc tên hoặc khi có người trả lời tin của trợ lý, ${limitText(g)}.`)) return;
    if (!turningOn && !await askConfirm(`Tạm dừng nhóm “${groupLabel(g)}”?\n\nTrợ lý ngừng đọc và trả lời nhóm này. Tự động gửi cũng sẽ tắt, khi bật lại cần bật lại tự động gửi.`)) return;
    busy(btn, true, turningOn ? "Đang bật…" : "Đang dừng…");
    try {
      await api(`/api/groups/${g.id}/${turningOn ? "enable" : "disable"}/`, { method: "POST" });
      toast(turningOn ? `Đã bật trợ lý cho nhóm “${groupLabel(g)}”.` : `Đã tạm dừng nhóm “${groupLabel(g)}”.`);
      viewGroups();
    } catch (e) { toast(e.message, "error"); busy(btn, false, turningOn ? "Bật trợ lý" : "Tạm dừng"); }
  };
  const toggleAutoSend = async (ev) => {
    const btn = ev.currentTarget;
    if (!g.auto_send && !await askConfirm(`Bật tự động gửi cho nhóm “${groupLabel(g)}”?\n\nTrợ lý sẽ gửi thẳng câu trả lời vào nhóm ngay, KHÔNG chờ anh duyệt từng tin, ${limitText(g)}. Tin nào không gửi được sẽ nằm lại ở “Chờ duyệt” kèm lý do.`)) return;
    busy(btn, true, "Đang lưu…");
    try {
      await api(`/api/groups/${g.id}/auto-send/`, { method: "POST" });
      toast(g.auto_send ? `Đã tắt tự động gửi cho nhóm “${groupLabel(g)}”.` : `Đã bật tự động gửi cho nhóm “${groupLabel(g)}”.`);
      viewGroups();
    } catch (e) { toast(e.message, "error"); busy(btn, false, g.auto_send ? "Tắt tự động gửi" : "Bật tự động gửi"); }
  };
  const pendingBtn = g.pending_drafts
    ? h("button", { class: "btn small pending-pill", onclick: (ev) => { ev.preventDefault(); ev.stopPropagation(); groupMainTab = "drafts"; showGroupDrafts(g, "pending"); }, text: `${g.pending_drafts} chờ duyệt →`, "aria-label": `Xem ${g.pending_drafts} tin chờ duyệt của nhóm ${groupLabel(g)}` })
    : null;
  // Công tắc nằm ngay trên dòng thu gọn để bật/tắt nhanh mà không phải mở từng nhóm.
  const quickToggle = g.status !== "removed" && can("owner")
    ? h("button", { class: "btn small" + (g.status === "active" ? " ghost" : " primary"), onclick: (ev) => { ev.preventDefault(); ev.stopPropagation(); toggle(ev); }, text: g.status === "active" ? "Tạm dừng" : "Bật" })
    : null;
  return h("details", { class: "fold card group-row" },
    h("summary", {},
      h("span", { class: "grow ellipsis", title: groupLabel(g) },
        h("strong", { text: groupLabel(g) }),
        h("span", { class: "small muted", text: ` · ${fmtNum(g.member_count)} thành viên` })),
      pendingBtn,
      g.status === "active" ? chip(g.auto_send ? "Tự động" : "Chờ duyệt", g.auto_send ? "ok" : "") : chip(label("group_status", g.status), statusKind),
      quickToggle),
    h("div", { class: "small", text: groupModeText(g) }),
    h("div", { class: "row small muted" },
      g.channel_name ? h("span", { text: `Kênh: ${g.channel_name} ·` }) : null,
      roleChip(g.channel_identity),
      h("span", { text: limitText(g) }),
      h("span", { text: "· Gửi gần nhất: " + (g.last_sent_at ? fmtTime(g.last_sent_at) : "chưa có") }),
      originChip(g.data_origin)),
    g.status === "removed" ? h("div", { class: "banner warn small", text: "Trợ lý đã bị mời ra khỏi nhóm này." }) : null,
    h("div", { class: "row" },
      h("button", { class: "btn small ghost", onclick: () => { groupMainTab = "drafts"; showGroupDrafts(g, g.pending_drafts ? "pending" : "sent"); }, text: "Xem tin của nhóm" }),
      g.status === "active" && can("owner") ? h("button", { class: "btn small ghost", onclick: toggleAutoSend, text: g.auto_send ? "Tắt tự động gửi" : "Bật tự động gửi" }) : null));
}

// Why a pending reply did not go out on its own, in words the owner can act on.
function groupDraftHoldNote(d) {
  if (d.status !== "pending") return null;
  if (d.group_status !== "active") {
    return h("div", { class: "banner warn small", text: `Nhóm đang ${label("group_status", d.group_status).toLowerCase()}, chưa gửi được. Bật lại nhóm trong “Danh sách nhóm” để gửi.` });
  }
  if (d.group_auto_send) {
    return h("div", { class: "banner warn small" },
      h("strong", { text: "Nhóm bật Tự động gửi nhưng tin này bị giữ lại." }),
      h("span", { text: d.hold_reason ? "Lý do: " + d.hold_reason : "Lý do: chưa ghi nhận (thường là hết hạn mức trả lời của nhóm hoặc mất kết nối Zalo lúc gửi)." }),
      h("span", { text: "Kiểm tra nội dung rồi bấm Gửi để gửi tay." }));
  }
  return d.hold_reason ? h("div", { class: "banner warn small", text: "Lần gửi trước lỗi: " + d.hold_reason }) : null;
}

function groupDraftCard(d) {
  const pending = d.status === "pending";
  const statusKind = { pending: "warn", sent: "ok", rejected: "danger", expired: "" }[d.status] || "";
  const asker = d.trigger_from_name || "Thành viên";
  const errorSlot = h("div", { role: "alert" });
  const head = h("div", { class: "row" },
    h("span", { class: "group-target grow" },
      h("span", { class: "muted small", text: "Nhóm" }),
      h("strong", { class: "ellipsis", text: d.group_name, title: d.group_name })),
    chip(label("draft_status", d.status), statusKind));
  const original = h("div", { class: "stack-tight" },
    h("div", { class: "row small muted" }, h("span", { class: "grow", text: `${asker} hỏi` }), h("span", { text: fmtTime(d.trigger_at || d.created_at) })),
    h("div", { class: "quote", text: d.trigger_text || "(không có nội dung chữ)" }));
  if (!pending) {
    const who = d.status === "sent"
      ? (d.sent_by === "auto" ? "Tự động gửi" : "Gửi bởi " + (d.handled_by_name || "người duyệt"))
      : d.status === "rejected" ? "Từ chối bởi " + (d.handled_by_name || "người duyệt") : "Không được xử lý kịp";
    return h("article", { class: "card stack" + (d.status === "sent" ? "" : " muted-card") },
      head, original,
      h("div", { class: "stack-tight" },
        h("div", { class: "small muted", text: d.status === "sent" ? "Trợ lý đã trả lời" : "Bản nháp (không gửi)" }),
        h("div", { class: "quote reply", text: d.draft_text })),
      h("div", { class: "row small muted" },
        h("span", { class: "grow", text: who }),
        h("span", { text: fmtTime(d.handled_at) })));
  }
  const text = h("textarea", { rows: "3", "aria-label": `Câu trả lời gửi vào nhóm ${d.group_name}` });
  text.value = d.draft_text;
  const sendBtn = h("button", { class: "btn primary grow", text: "Gửi vào nhóm" });
  const rejectBtn = h("button", { class: "btn ghost danger-text", text: "Từ chối" });
  const setBusy = (on, which) => {
    sendBtn.disabled = on; rejectBtn.disabled = on; text.disabled = on;
    sendBtn.textContent = on && which === "send" ? "Đang gửi…" : "Gửi vào nhóm";
    rejectBtn.textContent = on && which === "reject" ? "Đang từ chối…" : "Từ chối";
  };
  const fail = (e) => {
    errorSlot.replaceChildren(h("div", { class: "banner danger small", text: "Chưa gửi được: " + e.message }));
    toast(e.message, "error");
    setBusy(false);
  };
  const done = (msg) => { toast(msg); loadStats(); refreshPage(); };
  sendBtn.addEventListener("click", async () => {
    const body = text.value.trim();
    if (!body) { errorSlot.replaceChildren(h("div", { class: "banner danger small", text: "Câu trả lời đang trống." })); text.focus(); return; }
    errorSlot.replaceChildren();
    setBusy(true, "send");
    try {
      await api(`/api/group-drafts/${d.id}/send/`, { method: "POST", body: { text: body } });
      done(`Đã gửi vào nhóm “${d.group_name}”.`);
    } catch (e) { fail(e); }
  });
  rejectBtn.addEventListener("click", async () => {
    if (!await askConfirm(`Từ chối, không gửi câu trả lời này vào nhóm “${d.group_name}”?`)) return;
    setBusy(true, "reject");
    try {
      await api(`/api/group-drafts/${d.id}/reject/`, { method: "POST" });
      done("Đã từ chối, tin không được gửi.");
    } catch (e) { fail(e); }
  });
  return h("article", { class: "card stack" + (d.group_auto_send ? " held-card" : "") },
    head,
    groupDraftHoldNote(d),
    original,
    field(d.mention_name ? `Trả lời (sẽ nhắc @${d.mention_name})` : "Trả lời", text),
    errorSlot,
    h("div", { class: "row" }, sendBtn, rejectBtn));
}
