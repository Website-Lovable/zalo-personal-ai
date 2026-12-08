/* Trợ lý Zalo AI admin UI — Chờ chủ gửi: drafts the owner sends from their own Zalo.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

const OWNER_SEND_INTRO = "Kênh ở chế độ “Soạn sẵn, chủ tự gửi”: sao chép bản nháp, gửi trong Zalo của bạn rồi bấm “Đã gửi”.";

async function viewOwnerSends() {
  current = { live: (ev) => { if ((ev.type || "").startsWith("owner_send")) viewOwnerSends(); } };
  await page("Chờ chủ gửi", async () => {
    const data = await api("/api/owner-sends/?status=pending");
    const intro = h("p", { class: "muted small", text: OWNER_SEND_INTRO });
    if (!data.results.length) return h("div", { class: "stack" }, intro, empty("Không có nháp nào chờ gửi."));
    return h("div", { class: "stack" }, intro, h("div", { class: "list" }, data.results.map(ownerSendCard)));
  });
}

// One draft the owner copies and sends from their own Zalo (shared with "Việc cần làm").
function ownerSendCard(p) {
  const act = async (path, msg) => { try { await api(`/api/owner-sends/${p.id}/${path}/`, { method: "POST" }); toast(msg); loadStats(); refreshPage(); } catch (e) { toast(e.message, "error"); } };
  return h("article", { class: "card stack" },
    h("div", { class: "row spread" }, h("strong", { class: "grow ellipsis", text: p.contact_name || "Chờ chủ gửi" }), chip("Chủ tự gửi", "info"), originChip(p.data_origin)),
    p.customer_text ? h("div", {}, h("h3", { text: "Khách nhắn" }), h("div", { class: "quote", text: p.customer_text })) : null,
    h("div", {}, h("h3", { text: "Bản nháp để anh/chị gửi" }), h("div", { class: "quote draft", text: p.draft_text })),
    h("div", { class: "row small muted" }, h("span", { class: "grow", text: fmtTime(p.created_at) })),
    h("div", { class: "row" },
      h("button", { class: "btn", onclick: async () => { try { await navigator.clipboard.writeText(p.draft_text); toast("Đã sao chép."); } catch (e) { toast("Không sao chép được, hãy chọn và sao chép tay.", "error"); } }, text: "Sao chép" }),
      can("admin") ? h("button", { class: "btn primary grow", onclick: () => act("mark-sent", "Đã đánh dấu đã gửi."), text: "Đã gửi" }) : null,
      can("admin") ? h("button", { class: "btn ghost", onclick: () => act("dismiss", "Đã bỏ qua."), text: "Bỏ qua" }) : null),
    h("a", { class: "small", href: "#/conversations/" + p.conversation, text: "Xem hội thoại →" }));
}
