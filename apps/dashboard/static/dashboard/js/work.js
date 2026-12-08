/* Trợ lý Zalo AI admin UI — Việc cần làm: one inbox for everything that waits for a person
 * (customers asking for a human, AI drafts to approve, drafts the owner sends from their own
 * Zalo, replies in Zalo groups). Before V6.0 these lived on three separate pages.
 * Classic script (no build step): top-level names are shared with the other UI files. */
"use strict";

const WORK_TABS = [
  ["all", "Tất cả", (s) => s.work_total],
  ["human", "Cần người xử lý", (s) => s.pending_escalations],
  ["approvals", "Duyệt tin AI", (s) => (s.pending_approvals || 0) - (s.pending_escalations || 0)],
  ["owner", "Chủ tự gửi", (s) => s.pending_owner_sends],
  ["groups", "Nhóm Zalo", (s) => s.pending_group_drafts],
];
let workTab = "all"; // from the URL (#/work?tab=…), so Back and reload keep the tab

async function viewWork(tabParam) {
  workTab = tabParam && WORK_TABS.some(([k]) => k === tabParam) ? tabParam : "all";
  current = { live: (ev) => { if (/^(approval|owner_send|group_draft)/.test(ev.type || "")) viewWork(workTab); } };
  await page("Việc cần làm", async () => {
    const want = (...keys) => workTab === "all" || keys.includes(workTab);
    const none = Promise.resolve({ results: [] });
    const [stats, approvals, sends, drafts] = await Promise.all([
      api("/api/dashboard/stats/"),
      want("human", "approvals") ? api("/api/approvals/?status=pending&page_size=50") : none,
      want("owner") ? api("/api/owner-sends/?status=pending&page_size=50") : none,
      want("groups") && can("team_lead") ? api("/api/group-drafts/?status=pending&page_size=50").catch(() => ({ results: [] })) : none,
    ]);
    setStats(stats);
    const tabs = h("div", { class: "tabs", role: "group", "aria-label": "Loại việc" },
      WORK_TABS.filter(([k]) => k !== "groups" || can("team_lead")).map(([k, t, count]) => {
        const n = count(stats) || 0;
        return h("button", { class: "btn small" + (n && k !== "all" ? " has-count" : ""), "aria-pressed": String(workTab === k),
          onclick: () => { const target = "#/work" + (k === "all" ? "" : "?tab=" + k); if (location.hash === target) viewWork(k); else location.hash = target; }, text: n ? `${t} (${fmtNum(n)})` : t });
      }));

    const escalations = approvals.results.filter((a) => a.kind === "escalation");
    const reviews = approvals.results.filter((a) => a.kind !== "escalation")
      // Hot leads first: a buyer waiting is worth more than a routine draft.
      .sort((a, b) => Number(!!b.is_hot_lead) - Number(!!a.is_hot_lead));
    const section = (key, title, hint, items, card, more) => {
      if (!want(key) || !items.length) return null;
      return h("section", { class: "stack" },
        h("div", { class: "row spread section-head" }, h("h2", { class: "grow", text: `${title} (${fmtNum(items.length)})` }), more || null),
        hint ? h("p", { class: "muted small", text: hint }) : null,
        h("div", { class: "list" }, items.map(card)));
    };
    const sections = [
      section("human", "Khách cần người xử lý", "Khách đòi gặp người, hoặc AI không chắc nên trả lời. Hãy trả lời sớm.", escalations, approvalCard),
      section("approvals", "Tin AI soạn chờ duyệt", "Sửa nếu cần rồi bấm “Duyệt & gửi”.", reviews, approvalCard,
        h("a", { class: "small", href: "#/approvals", text: "Lịch sử duyệt →" })),
      section("owner", "Bản nháp chủ tự gửi", OWNER_SEND_INTRO, sends.results, ownerSendCard),
      section("groups", "Trả lời trong nhóm Zalo", null, drafts.results, groupDraftCard,
        h("a", { class: "small", href: "#/groups", text: "Trang Nhóm Zalo →" })),
    ].filter(Boolean);
    const body = sections.length ? sections : [h("div", { class: "empty card flat stack" },
      h("strong", { text: workTab === "all" ? "Không còn việc nào chờ bạn." : "Không có việc nào ở mục này." }),
      h("span", { class: "muted small", text: "Tin mới cần người sẽ hiện ở đây ngay khi có." }))];
    return h("div", { class: "stack" }, tabs, ...body);
  });
}
