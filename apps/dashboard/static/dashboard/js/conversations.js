/* Trợ lý Zalo AI admin UI — Hội thoại: an inbox with the list and the open chat side by side
 * on a computer, one at a time (with a back button) on a phone. Live events redraw only the
 * part that changed, and a reply being typed survives every redraw.
 * Classic script (no build step): top-level names are shared with the other UI files. */
"use strict";

// Quick filters, sent to the API as ?view= (see ConversationViewSet.VIEWS).
const INBOX_VIEWS = [
  ["", "Tất cả"],
  ["unanswered", "Chưa trả lời"],
  ["hot", "🔥 Lead nóng"],
  ["takeover", "Đang tiếp quản"],
  ["ai_off", "Tắt AI"],
  ["mine", "Của tôi"],
];
let conversationQuery = "";
let inboxView = "";
let inboxSelected = null;
const composerDrafts = {}; // conversation id -> reply being typed (kept across redraws)

function viewConversations(view) {
  // #/conversations?view=hot opens the inbox already filtered (links from "Hôm nay").
  if (view !== undefined && INBOX_VIEWS.some(([k]) => k === view) && view !== inboxView) {
    inboxView = view;
    const root = document.getElementById("inbox");
    if (root) root.remove();
  }
  return viewInbox(null);
}
function viewConversation(id) { return viewInbox(Number(id)); }

async function viewInbox(id) {
  inboxSelected = id;
  current = { live: inboxLive, keepsDrafts: true };
  let root = document.getElementById("inbox");
  if (!root) {
    root = h("div", { id: "inbox", class: "inbox" },
      h("section", { id: "inbox-list", class: "inbox-list", "aria-label": "Danh sách hội thoại" }),
      h("section", { id: "inbox-chat", class: "inbox-chat", "aria-label": "Nội dung hội thoại" }));
    mount(shell("Hội thoại", root));
    renderInboxList();
  } else {
    markInboxSelected();
  }
  root.classList.toggle("has-chat", !!id);
  await renderInboxChat(id);
}

function inboxLive(ev) {
  const type = ev.type || "";
  if (type === "message.inbound" || type.startsWith("conversation") || type.startsWith("approval")) renderInboxList();
  if (inboxSelected && (ev.conversation_id === inboxSelected || type.startsWith("approval"))) renderInboxChat(inboxSelected, { keepScroll: true });
}

// --- List pane ----------------------------------------------------------------------
function previewText(c) {
  const m = c.last_message;
  if (!m) return "Chưa có tin nhắn";
  const who = m.direction === "inbound" ? "" : m.is_ai_generated ? "AI: " : "Bạn: ";
  return who + (m.text || label("message_type", m.message_type));
}

function inboxRow(c) {
  const unanswered = c.last_message && c.last_message.direction === "inbound";
  return h("a", {
    class: "inbox-row" + (unanswered ? " unanswered" : "") + (c.id === inboxSelected ? " selected" : ""),
    href: "#/conversations/" + c.id, "data-id": c.id, "aria-current": c.id === inboxSelected ? "true" : null,
  },
    h("div", { class: "row" },
      h("strong", { class: "ellipsis grow", text: c.contact_name || "#" + c.contact }),
      h("span", { class: "small muted nowrap", text: fmtTime(c.last_message_at) })),
    h("div", { class: "preview ellipsis", text: previewText(c) }),
    c.channel_identity && nickText(c.channel_identity) ? h("div", { class: "nick-line small muted ellipsis", title: "Tài khoản Zalo nhận cuộc trò chuyện này", text: "Qua nick: " + nickText(c.channel_identity) }) : null,
    h("div", { class: "row tags" },
      c.channel_identity && c.channel_identity.role ? roleChip(c.channel_identity) : null,
      unanswered ? chip("Chưa trả lời", "warn") : null,
      c.is_hot_lead ? chip("🔥 Lead nóng", "danger") : null,
      c.human_takeover ? chip("Đang tiếp quản", "warn") : !c.ai_enabled ? chip("Tắt AI") : null,
      c.assigned_to_name ? chip("NV: " + c.assigned_to_name) : null,
      originChip(c.data_origin)));
}

function markInboxSelected() {
  for (const el of document.querySelectorAll(".inbox-row")) {
    const on = Number(el.dataset.id) === inboxSelected;
    el.classList.toggle("selected", on);
    if (on) el.setAttribute("aria-current", "true"); else el.removeAttribute("aria-current");
  }
}

let inboxListSeq = 0;
async function renderInboxList() {
  const pane = document.getElementById("inbox-list");
  if (!pane) return;
  if (!pane.dataset.ready) {
    pane.dataset.ready = "1";
    const search = h("input", { type: "search", placeholder: "Tìm theo tên khách…", value: conversationQuery, "aria-label": "Tìm hội thoại" });
    search.addEventListener("input", debounce(() => { conversationQuery = search.value; renderInboxList(); }, 300));
    const filters = h("div", { class: "tabs scroll-x", role: "group", "aria-label": "Lọc hội thoại" },
      INBOX_VIEWS.map(([k, t]) => h("button", { class: "btn small", "data-view": k, "aria-pressed": String(inboxView === k), text: t, onclick: () => {
        inboxView = k;
        for (const b of filters.querySelectorAll("button")) b.setAttribute("aria-pressed", String(b.dataset.view === k));
        renderInboxList();
      } })));
    pane.append(h("div", { class: "inbox-tools stack-tight" }, search, filters), h("div", { id: "inbox-results", class: "inbox-results" }, loading()));
  }
  const results = document.getElementById("inbox-results");
  const mine = ++inboxListSeq;
  const q = conversationQuery.trim();
  let data;
  try {
    data = await api("/api/conversations/?open=1&page_size=30" + (inboxView ? "&view=" + inboxView : "") + (q ? "&search=" + encodeURIComponent(q) : ""));
  } catch (e) { if (mine === inboxListSeq) results.replaceChildren(errorBox(e)); return; }
  if (mine !== inboxListSeq) return; // a newer search already answered
  const box = h("div", { class: "inbox-rows" }, data.results.map(inboxRow));
  const emptyText = q ? "Không tìm thấy hội thoại." : inboxView ? "Không có hội thoại nào ở bộ lọc này." : can("admin") ? "Chưa có hội thoại nào." : "Chưa có hội thoại nào thuộc kênh bạn được xem. Nếu thiếu, nhờ quản trị cấp kênh ở Cài đặt › Nhân viên.";
  results.replaceChildren(data.results.length ? box : empty(emptyText), moreButton(box, data.next, inboxRow) || "");
}

// --- Chat pane ----------------------------------------------------------------------
let inboxChatSeq = 0;
async function renderInboxChat(id, opts = {}) {
  const pane = document.getElementById("inbox-chat");
  if (!pane) return;
  if (!id) {
    pane.replaceChildren(h("div", { class: "empty card flat inbox-placeholder", text: "Chọn một hội thoại bên trái để xem và trả lời." }));
    return;
  }
  const mine = ++inboxChatSeq;
  const oldList = pane.querySelector(".messages");
  const oldScroll = oldList ? oldList.scrollTop : null;
  if (!opts.keepScroll) pane.replaceChildren(loading());
  let conv, msgs, contact;
  try {
    [conv, msgs] = await Promise.all([api(`/api/conversations/${id}/`), api(`/api/conversations/${id}/messages/?latest=1&page_size=100`)]);
    contact = await api(`/api/contacts/${conv.contact}/`);
  } catch (e) { if (mine === inboxChatSeq) pane.replaceChildren(errorBox(e)); return; }
  if (mine !== inboxChatSeq || inboxSelected !== id) return;
  pane.replaceChildren(chatView(id, conv, msgs, contact));
  const list = pane.querySelector(".messages");
  if (list) list.scrollTop = opts.keepScroll && oldScroll !== null ? oldScroll : list.scrollHeight;
}

function chatView(id, conv, msgs, contact) {
  const list = h("div", { class: "messages" }, msgs.results.length ? msgs.results.map((m) => h("div", { class: "bubble " + (m.direction === "inbound" ? "in" : "out") },
    m.content,
    h("div", { class: "meta" }, fmtTime(m.created_at) + (m.direction === "outbound" ? (m.is_ai_generated ? (m.was_approved ? " · AI, đã duyệt" : " · AI tự gửi") : " · Nhân viên") : ""),
      m.direction === "outbound" && m.is_ai_generated ? h("button", { type: "button", class: "link-btn why-btn", text: "Vì sao?", "aria-label": "Vì sao AI trả lời tin này", onclick: () => showWhy(m.id) }) : null))) : empty("Chưa có tin nhắn."));
  const act = async (path, body, msg) => {
    try { await api(`/api/conversations/${id}/${path}`, { method: path ? "POST" : "PATCH", body }); toast(msg); renderInboxChat(id); renderInboxList(); }
    catch (e) { toast(e.message, "error"); }
  };
  const controls = can("admin") ? h("div", { class: "row" },
    conv.human_takeover
      ? h("button", { class: "btn small", onclick: () => act("release/", undefined, "Đã trả hội thoại cho AI."), text: "Trả cho AI" })
      : h("button", { class: "btn small", onclick: () => act("takeover/", {}, "Bạn đang tiếp quản; AI im lặng."), text: "Tiếp quản" }),
    h("button", { class: "btn small ghost", onclick: () => act("", { ai_enabled: !conv.ai_enabled }, conv.ai_enabled ? "Đã tắt AI cho hội thoại này." : "Đã bật AI cho hội thoại này."), text: conv.ai_enabled ? "Tắt AI hội thoại này" : "Bật AI hội thoại này" })) : null;

  let composer = null;
  if (can("admin")) {
    const box = h("textarea", { "aria-label": "Soạn tin trả lời", placeholder: "Nhập tin trả lời… (Ctrl+Enter để gửi)", rows: 2, value: composerDrafts[id] || "" });
    const send = h("button", { class: "btn primary", text: "Gửi" });
    box.addEventListener("input", () => { composerDrafts[id] = box.value; });
    const doSend = async () => {
      if (!box.value.trim()) return;
      send.disabled = true;
      try {
        const res = await api(`/api/conversations/${id}/reply/`, { method: "POST", body: { text: box.value } });
        delete composerDrafts[id];
        state.dirty = false;
        toast(res && res.detail ? res.detail : "Đã gửi.");
        renderInboxChat(id); renderInboxList();
      } catch (e) { toast(e.message, "error"); send.disabled = false; }
    };
    send.addEventListener("click", doSend);
    box.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); doSend(); } });
    composer = h("div", { class: "composer row" }, h("div", { class: "grow" }, box), send);
  }

  return h("div", { class: "chat stack" },
    h("div", { class: "card stack chat-head" },
      h("div", { class: "row spread" },
        h("a", { class: "btn small ghost back-link", href: "#/conversations", "aria-label": "Quay lại danh sách hội thoại", text: "← Danh sách" }),
        h("a", { href: "#/contacts/" + contact.id, class: "grow ellipsis" }, h("strong", { text: contact.display_name })),
        conv.is_hot_lead ? chip("🔥 Lead nóng", "danger") : null, originChip(conv.data_origin)),
      conv.channel_identity && nickText(conv.channel_identity)
        ? h("div", { class: "row small muted nick-line" }, h("span", { text: "Qua nick: " + nickText(conv.channel_identity) }), roleChip(conv.channel_identity)) : null,
      h("div", { class: "row" }, chip(label("relationship", contact.relationship_type)), chip(label("reply_permission", contact.reply_permission)), chip(label("consent", contact.consent_status), contact.has_consent ? "ok" : "")),
      conv.assigned_to ? h("div", { class: "row small muted" }, h("span", { text: "Phụ trách: " }), h("strong", { text: conv.assigned_to_name || conv.assigned_to })) : null,
      conv.human_takeover ? h("div", { class: "banner warn small", text: "Đang có người tiếp quản" + (conv.takeover_until ? " đến " + fmtTime(conv.takeover_until) : "") + ". AI không trả lời." }) : null,
      controls,
      notesPanel(id)),
    list,
    composer);
}

// Internal notes: for the team only, never sent to the contact, never read by the AI.
function notesPanel(id) {
  const box = h("div", { class: "stack-tight" }, loading());
  const load = async () => {
    let data;
    try { data = await api(`/api/conversations/${id}/notes/?page_size=50`); } catch (e) { box.replaceChildren(errorBox(e)); return; }
    summary.textContent = "Ghi chú nội bộ (" + data.count + ")";
    const row = (n) => h("div", { class: "note card flat" },
      h("div", { class: "note-body", text: n.body }),
      h("div", { class: "row small muted" }, h("span", { class: "grow", text: (n.author_name || "—") + " · " + fmtTime(n.created_at) }),
        can("staff") && (n.author === state.me.id || can("admin")) ? h("button", { type: "button", class: "link-btn", text: "Xóa", "aria-label": "Xóa ghi chú", onclick: async () => {
          if (!await askConfirm("Xóa ghi chú này?")) return;
          try { await api(`/api/conversations/${id}/notes/${n.id}/`, { method: "DELETE" }); load(); } catch (e) { toast(e.message, "error"); }
        } }) : null));
    const listBox = h("div", { class: "stack-tight" }, data.results.map(row));
    box.replaceChildren(data.results.length ? listBox : h("p", { class: "muted small", text: "Chưa có ghi chú. Ghi chú chỉ người trong nhóm thấy, không gửi cho khách, AI không đọc." }),
      moreButton(listBox, data.next, row) || "");
  };
  const summary = h("summary", { text: "Ghi chú nội bộ" });
  let form = null;
  if (can("staff")) {
    const input = h("textarea", { rows: 2, maxlength: "2000", placeholder: "Ví dụ: Khách hẹn gọi lại sáng thứ 2", "aria-label": "Ghi chú nội bộ mới" });
    const add = h("button", { type: "submit", class: "btn small", text: "Thêm ghi chú" });
    form = h("form", { class: "stack-tight" }, input, add);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!input.value.trim()) return;
      add.disabled = true;
      try { await api(`/api/conversations/${id}/notes/`, { method: "POST", body: { body: input.value } }); input.value = ""; state.dirty = false; load(); }
      catch (err) { toast(err.message, "error"); }
      add.disabled = false;
    });
  }
  const panel = h("details", { class: "notes-panel" }, summary, h("div", { class: "stack-tight" }, box, form));
  let loaded = false;
  panel.addEventListener("toggle", () => { if (panel.open && !loaded) { loaded = true; load(); } });
  return panel;
}
