/* Trợ lý Zalo AI admin UI — Duyệt: approval queue.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

// Approvals --------------------------------------------------------------------------
let approvalTab = "pending";
async function viewApprovals() {
  current = { live: (ev) => { if (ev.type && ev.type.startsWith("approval")) viewApprovals(); } };
  await page("Duyệt tin", async () => {
    const qs = approvalTab === "mine" ? "status=pending&mine=1" : "status=" + approvalTab;
    const data = await api("/api/approvals/?" + qs);
    const tabs = h("div", { class: "tabs", role: "group", "aria-label": "Lọc" },
      [["pending", "Chờ duyệt"], ["mine", "Của tôi"], ["approved", "Đã duyệt"], ["rejected", "Từ chối"], ["expired", "Hết hạn"]].map(([k, t]) =>
        h("button", { class: "btn small", "aria-pressed": String(approvalTab === k), onclick: () => { approvalTab = k; viewApprovals(); }, text: t })));
    const list = data.results.length ? h("div", { class: "list" }, data.results.map(approvalCard)) : empty(approvalTab === "mine" && !(state.me && state.me.staff_ref) ? "Tài khoản của bạn chưa có mã nhân viên (staff_ref) nên chưa có mục được giao." : "Không có mục nào.");
    return h("div", { class: "stack" }, tabs, list, data.results.length ? moreButton(list, data.next, approvalCard) : null);
  });
}

function approvalCard(a) {
  const pending = a.status === "pending";
  const text = h("textarea", { "aria-label": "Nội dung sẽ gửi", value: a.modified_response || a.proposed_response, disabled: pending ? null : true });
  const reasons = (a.reasons || []).map((r) => chip(L.reason(r), r.includes("sensitive") ? "warn" : ""));
  const decide = async (approve, btn) => {
    btn.disabled = true;
    const edited = text.value.trim() !== (a.proposed_response || "").trim();
    const body = approve ? (edited ? { modified_response: text.value } : {}) : { reason: "" };
    try {
      await api(`/api/approvals/${a.id}/${approve ? "approve" : "reject"}/`, { method: "POST", body });
      toast(approve ? "Đã duyệt và gửi." : "Đã từ chối.");
      loadStats(); refreshPage();
    } catch (e) { toast(e.message, "error"); btn.disabled = false; }
  };
  const approveBtn = h("button", { class: "btn primary grow", text: a.kind === "escalation" && !a.proposed_response ? "Gửi câu trả lời" : "Duyệt & gửi" });
  approveBtn.addEventListener("click", () => decide(true, approveBtn));
  const rejectBtn = h("button", { class: "btn", text: "Từ chối" });
  rejectBtn.addEventListener("click", () => decide(false, rejectBtn));
  return h("article", { class: "card stack" },
    h("div", { class: "row spread" },
      h("strong", { class: "grow ellipsis", text: a.contact_name || "Liên hệ #" + a.contact }),
      a.is_hot_lead ? chip("🔥 Lead nóng" + (a.hot_lead_keyword ? ": " + a.hot_lead_keyword : ""), "danger") : null,
      a.kind === "escalation" ? chip("Cần người xử lý", "danger") : chip(label("approval_source", a.source), a.source === "aiva_outreach" ? "info" : ""),
      originChip(a.data_origin)),
    a.message_text ? h("div", {}, h("h3", { text: "Khách nhắn" }), h("div", { class: "quote", text: a.message_text })) : null,
    reasons.length ? h("div", { class: "row" }, reasons) : null,
    h("div", {}, h("h3", { text: a.kind === "escalation" && !a.proposed_response ? "Câu trả lời (AI không soạn được, hãy tự viết)" : "Bản nháp" }), text),
    a.send_error ? h("div", { class: "banner danger small", text: "Lần gửi trước lỗi: " + a.send_error }) : null,
    h("div", { class: "row small muted" },
      h("span", { class: "grow", text: (a.owner_staff_ref ? "Phụ trách: " + (a.owner_staff_name || a.owner_staff_ref) + " · " : "") + "Độ tin cậy AI " + Math.round((a.ai_confidence || 0) * 100) + "%" }),
      h("span", { text: pending ? "Hết hạn " + fmtTime(a.expires_at) : label("approval_status", a.status) })),
    pending ? h("div", { class: "row" }, approveBtn, rejectBtn) : null,
    a.conversation ? h("a", { class: "small", href: "#/conversations/" + a.conversation, text: "Xem hội thoại →" }) : null);
}
