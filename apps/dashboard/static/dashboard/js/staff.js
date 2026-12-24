/* Trợ lý Zalo AI admin UI — Nhân viên và Nhật ký hệ thống.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

// --- Nhân viên ------------------------------------------------------------------------
// Roles a person can be given here. "Chủ tài khoản" is not in the list on purpose: a tenant
// has exactly one, and the server refuses to create or delete it from this page.
const ASSIGNABLE_ROLES = ["admin", "team_lead", "staff", "viewer"];
// What each role may do, in the words a person uses — shown beside the role and inside the
// confirmation box, so nobody has to guess what "Trưởng nhóm" unlocks.
const ROLE_CAN = {
  owner: "Toàn quyền: đổi gói, thanh toán, thêm và xóa người dùng, mọi cài đặt.",
  admin: "Sửa cài đặt, kênh Zalo, quy tắc trả lời, mời nhân viên. Không đổi gói, không thanh toán, không xóa người dùng.",
  team_lead: "Duyệt tin, xem thống kê, quản lý nhóm Zalo. Không sửa cài đặt tài khoản.",
  staff: "Trả lời khách và duyệt tin. Không sửa cài đặt, không xem thống kê.",
  viewer: "Chỉ xem. Không gửi tin, không sửa gì.",
};
// Người dùng được gọi bằng tên thật nếu có; tên đăng nhập thường chính là email, nên chỉ in
// thêm email khi nó khác tên đăng nhập (lỗi cũ: in email hai lần trên cùng một dòng).
const personName = (u) => [u.first_name, u.last_name].filter(Boolean).join(" ").trim() || u.username;
function personSub(u) {
  const name = personName(u);
  const bits = [];
  if (u.username && u.username !== name) bits.push(u.username);
  if (u.email && u.email !== u.username && u.email !== name) bits.push(u.email);
  if (u.phone) bits.push(u.phone);
  if (u.staff_ref) bits.push("Mã nhân viên " + u.staff_ref);
  return bits.join(" · ");
}

let staffQuery = "";

function staffRow(u, after) {
  const isMe = !!(state.me && state.me.id === u.id);
  const editable = can("owner") && u.role !== "owner" && !isMe;
  const sub = personSub(u);
  let roleControl;
  if (editable) {
    const sel = select("role_" + u.id, Object.fromEntries(ASSIGNABLE_ROLES.map((r) => [r, label("role", r)])), u.role, { "aria-label": "Vai của " + personName(u) });
    sel.addEventListener("change", async () => {
      const to = sel.value;
      const ok = await askConfirm(
        `Đổi vai của “${personName(u)}” thành “${label("role", to)}”?\n\n${ROLE_CAN[to]}`,
        { okText: "Đổi vai", danger: false });
      if (!ok) { sel.value = u.role; return; }
      try { await api(`/api/users/${u.id}/`, { method: "PATCH", body: { role: to } }); u.role = to; toast("Đã đổi vai thành " + label("role", to) + "."); after(); }
      catch (e) { toast(e.message, "error"); sel.value = u.role; }
    });
    roleControl = h("div", { class: "field role-field" }, h("label", { for: sel.id, text: "Vai" }), sel);
  } else {
    roleControl = chip(label("role", u.role), u.role === "owner" ? "ok" : "");
  }
  // Khóa đăng nhập là cách gỡ lại được, nên đứng cùng các nút thường.
  const lock = editable ? h("button", { class: "btn small", text: u.is_active ? "Khóa đăng nhập" : "Mở khóa đăng nhập" }) : null;
  if (lock) lock.addEventListener("click", async () => {
    const on = !u.is_active;
    const ok = await askConfirm(on
      ? `Mở khóa đăng nhập cho “${personName(u)}”?\n\nNgười này đăng nhập lại được ngay, với vai ${label("role", u.role)}.`
      : `Khóa đăng nhập của “${personName(u)}”?\n\nNgười này không vào được nữa cho tới khi bạn mở khóa. Dữ liệu và vai vẫn giữ nguyên.`,
    { okText: on ? "Mở khóa" : "Khóa", danger: !on });
    if (!ok) return;
    try { await api(`/api/users/${u.id}/`, { method: "PATCH", body: { is_active: on } }); toast(on ? "Đã mở khóa đăng nhập." : "Đã khóa đăng nhập."); after(); }
    catch (e) { toast(e.message, "error"); }
  });
  // Xóa người dùng là việc không gỡ lại được, nên nằm riêng trong khu "Thao tác nguy hiểm",
  // không đứng lẫn với các nút thường, và vẫn hỏi lại một lần nữa khi bấm.
  const danger = canDeleteUser(u) ? h("details", { class: "danger-zone small" },
    h("summary", {}, h("span", { class: "danger-mark", "aria-hidden": "true", text: "!" }), h("span", { text: "Thao tác nguy hiểm" })),
    h("div", { class: "stack-tight" },
      h("p", { class: "muted small", text: "Xóa thì người này không đăng nhập được nữa và không hoàn tác được. Hội thoại, tin nhắn và nhật ký thao tác vẫn giữ nguyên. Muốn tạm ngăn người này vào thì dùng “Khóa đăng nhập” ở trên." }),
      h("div", { class: "row" }, deleteUserButton(u, after)))) : null;
  return h("article", { class: "card stack-tight staff-card", "data-user": u.id, "data-role": u.role },
    h("div", { class: "row spread" },
      h("div", { class: "grow" },
        h("strong", { class: "ellipsis", text: personName(u) + (isMe ? " (bạn)" : "") }),
        sub ? h("div", { class: "muted small ellipsis", text: sub }) : null),
      u.is_active ? null : chip("Đã khóa", "danger"),
      roleControl),
    h("p", { class: "muted small role-can", text: ROLE_CAN[u.role] || "" }),
    lock ? h("div", { class: "row" }, lock) : null,
    danger);
}

async function viewSettingsStaff() {
  current = null;
  await page("Nhân viên", async () => {
    const [plan, invites] = await Promise.all([
      api("/api/plan/").catch(() => null),
      can("admin") ? api("/api/invites/") : Promise.resolve({ results: [] }),
    ]);
    const list = await searchableList({
      key: "staff",
      placeholder: "Tìm nhân viên theo tên hoặc email…",
      query: () => staffQuery,
      setQuery: (q) => { staffQuery = q; },
      url: (q) => "/api/users/" + (q ? "?search=" + encodeURIComponent(q) : ""),
      row: (u) => staffRow(u, viewSettingsStaff),
      emptyText: (q) => (q ? "Không tìm thấy ai khớp “" + q + "”." : "Chưa có người dùng nào ngoài bạn."),
    });

    const seats = plan && plan.limits && plan.limits.max_users
      ? h("p", { class: "muted small", id: "staff-seats", text: "Gói " + (TIER_NAME[plan.tier] || plan.tier) + " cho " + plan.limits.max_users + " người dùng; đang dùng " + (plan.usage.users || 0) + ". Mỗi lời mời đã nhận cũng tính một người." })
      : null;

    // Chỉ hiện lời mời còn hiệu lực lên trước; lời mời đã dùng/hết hạn gấp lại cho gọn.
    const inviteRow = (inv) => h("div", { class: "row small invite-row" },
      h("span", { class: "grow ellipsis", text: inv.email || "(chưa gắn email)" }),
      chip(label("role", inv.role)),
      inv.is_valid ? chip("Còn hiệu lực đến " + fmtTime(inv.expires_at), "ok") : chip("Đã dùng hoặc hết hạn"),
      can("admin") && inv.is_valid ? h("button", { class: "btn small", onclick: () => { navigator.clipboard.writeText(inv.invite_url || "").then(() => toast("Đã copy link mời.")); }, text: "Copy link" }) : null,
      can("admin") ? h("button", { class: "btn small ghost danger-text", onclick: async () => { if (!await askConfirm("Thu hồi lời mời này?\n\nAi có link cũ sẽ không dùng được nữa. Bạn có thể tạo link mới bất cứ lúc nào.", { okText: "Thu hồi" })) return; try { await api(`/api/invites/${inv.id}/`, { method: "DELETE" }); toast("Đã thu hồi lời mời."); viewSettingsStaff(); } catch (e) { toast(e.message, "error"); } }, text: "Thu hồi" }) : null);
    const live = invites.results.filter((i) => i.is_valid);
    const stale = invites.results.filter((i) => !i.is_valid);
    const inviteCard = h("div", { class: "card stack", id: "invite-list" },
      h("h2", { text: "Lời mời đã tạo" }),
      live.length ? h("div", { class: "stack-tight" }, live.map(inviteRow)) : h("p", { class: "muted small", text: "Không có lời mời nào còn hiệu lực." }),
      stale.length ? h("details", { class: "small" }, h("summary", { text: "Lời mời đã dùng hoặc hết hạn (" + stale.length + ")" }), h("div", { class: "stack-tight" }, stale.map(inviteRow))) : null);

    let createInvite = null;
    if (can("admin")) {
      const email = h("input", { id: "inv_email", type: "email", placeholder: "email@domain.com (không bắt buộc)" });
      const role = select("inv_role", Object.fromEntries(ASSIGNABLE_ROLES.map((r) => [r, label("role", r)])), "staff");
      const hint = h("p", { class: "muted small", id: "inv_role_hint", text: ROLE_CAN.staff });
      role.addEventListener("change", () => { hint.textContent = ROLE_CAN[role.value] || ""; });
      const btn = h("button", { class: "btn primary block", text: "Tạo link mời" });
      btn.addEventListener("click", async () => {
        try {
          const inv = await api("/api/invites/", { method: "POST", body: { email: email.value.trim(), role: role.value } });
          await navigator.clipboard.writeText(inv.invite_url || "").catch(() => {});
          toast("Đã tạo và copy link mời."); viewSettingsStaff();
        } catch (e) { toast(e.message, "error"); }
      });
      createInvite = h("div", { class: "card stack", id: "invite-form" }, h("h2", { text: "Mời nhân viên mới" }),
        h("p", { class: "muted small", text: "Link mời dùng được một lần và hết hạn sau 7 ngày. Người nhận tự đặt mật khẩu khi mở link." }),
        field("Email (tùy chọn)", email), field("Vai trò", role), hint, btn);
    }

    return h("div", { class: "stack" },
      h("div", { class: "card stack" },
        h("div", { class: "row spread" }, h("h2", { text: "Người dùng hiện tại" }), can("owner") ? null : chip("Chỉ chủ tài khoản được đổi vai và xóa", "warn")),
        seats, list),
      inviteCard,
      createInvite);
  });
}

// --- Nhật ký hệ thống -----------------------------------------------------------------
// Keys match AUDIT_GROUPS in apps/accounts/views.py.
const AUDIT_GROUP = {
  "": "Tất cả",
  nguoi_dung: "Người dùng",
  kenh: "Kênh Zalo",
  tro_ly: "Trợ lý AI",
  tin_nhan: "Tin nhắn & duyệt",
  khach_hang: "Khách hàng",
  goi_thanh_toan: "Gói & thanh toán",
  he_thong: "Hệ thống",
};
// Mã hành động nói tiếng người. Mã nào chưa có ở đây thì hiện nguyên mã (chỉ quản trị nền
// tảng mới thấy mã), để không bịa nghĩa cho một việc mình chưa biết.
const AUDIT_ACTION = {
  "user.created": "Tạo người dùng",
  "user.updated": "Sửa người dùng",
  "user.deleted": "Xóa người dùng",
  "user.invite_accepted": "Nhận lời mời và tạo tài khoản",
  "invite.deleted": "Thu hồi lời mời",
  "channel_member.added": "Giao kênh cho nhân viên",
  "auth.login": "Đăng nhập",
  "auth.login_failed": "Đăng nhập sai mật khẩu",
  "auth.logout": "Đăng xuất",
  "auth.password_reset_requested": "Xin đặt lại mật khẩu",
  "auth.password_reset_done": "Đã đặt lại mật khẩu",
  "auth.password_reset_unknown_email": "Xin đặt lại mật khẩu cho email lạ",
  "auth.signup_verify_sent": "Gửi email xác minh đăng ký",
  "auth.signup_verified": "Xác minh email đăng ký",
  "channel.connected": "Kết nối kênh Zalo",
  "channel.connect_failed": "Kết nối kênh Zalo thất bại",
  "channel.disconnected": "Ngắt kết nối kênh Zalo",
  "channel.deleted": "Xóa kênh Zalo",
  "channel.credentials_changed": "Đổi khóa kết nối kênh",
  "channel.contacts_sync_requested": "Yêu cầu đồng bộ danh bạ",
  "channel.contacts_synced": "Đã đồng bộ danh bạ",
  "channel.moved_in": "Chuyển kênh vào tài khoản này",
  "channel.moved_out": "Chuyển kênh sang tài khoản khác",
  "channel.oauth_started": "Bắt đầu cấp quyền Zalo",
  "channel.oauth_failed": "Cấp quyền Zalo thất bại",
  "channel.persona_changed": "Đổi vai trò trợ lý của kênh",
  "channel.risk_acknowledged": "Chủ tài khoản xác nhận rủi ro Zalo cá nhân",
  "channel.token_refreshed": "Làm mới khóa kênh",
  "channel.token_refresh_failed": "Làm mới khóa kênh thất bại",
  "channel.personal_login_started": "Bắt đầu quét mã QR",
  "channel.personal_logged_in": "Đăng nhập Zalo cá nhân",
  "channel.personal_logged_out": "Đăng xuất Zalo cá nhân",
  "channel.personal_login_failed": "Quét mã QR thất bại",
  "channel.personal_login_rejected": "Từ chối đăng nhập Zalo cá nhân",
  "channel.personal_disconnected": "Mất kết nối Zalo cá nhân",
  "channel.personal_emergency_stop": "Dừng khẩn cấp kênh Zalo cá nhân",
  "channel.personal_auto_stopped": "Kênh tự dừng vì Zalo hạn chế",
  "channel.personal_resumed": "Chạy lại kênh Zalo cá nhân",
  "channel.personal_send_failed": "Gửi tin Zalo cá nhân thất bại",
  "channel.personal_session_refreshed": "Làm mới phiên Zalo cá nhân",
  "channel.personal_session_restored": "Khôi phục phiên Zalo cá nhân",
  "channel.personal_account_released": "Nhả tài khoản Zalo cá nhân",
  "ai.auto_reply_sent": "AI tự gửi tin trả lời",
  "ai.emergency_stop": "Dừng khẩn cấp AI",
  "ai.resumed": "Bật lại AI",
  "ai.preview_text": "Thử AI",
  "ai_control.updated": "Đổi cài đặt điều khiển AI",
  "ai_skill.updated": "Bật hoặc tắt kỹ năng AI",
  "design.image_refused": "AI từ chối vẽ ảnh",
  "music.song_refused": "AI từ chối sáng tác",
  "knowledge_doc.uploaded": "Tải tài liệu lên kho tri thức",
  "knowledge_doc.published_gifts": "Đưa tài liệu vào kho quà",
  "knowledge_source.synced": "Đồng bộ nguồn kho tri thức",
  "message.reply_queued": "Xếp hàng gửi tin trả lời",
  "message.sent_by_staff": "Người gửi tin tay",
  "message.send_failed": "Gửi tin thất bại",
  "reply.queued_for_owner": "Chuyển bản nháp cho chủ gửi",
  "approval.created.aiva_outreach": "Tạo tin chăm sóc chờ duyệt",
  "approval.rejected": "Từ chối bản nháp",
  "approval.send_failed": "Gửi bản nháp đã duyệt thất bại",
  "conversation.note_added": "Thêm ghi chú hội thoại",
  "conversation.note_deleted": "Xóa ghi chú hội thoại",
  "conversation.takeover_auto": "Người tiếp quản hội thoại",
  "conversation.takeover_released": "Trả hội thoại lại cho AI",
  "contact.consent_changed": "Đổi trạng thái đồng ý liên hệ",
  "contact.crs_upserted": "Cập nhật khách sang phần mềm quản lý khách",
  "crs.lead_captured": "Ghi nhận khách để lại số",
  "crs.lead_held": "Giữ lại khách để lại số",
  "crs.lead_merged": "Gộp khách trùng",
  "crs.lead_push_failed": "Đẩy khách sang phần mềm quản lý khách thất bại",
  "crs.lead_retry": "Thử đẩy khách lại",
  "crs.owner_notified": "Báo chủ tài khoản có khách mới",
  "crs.handoff_sent": "Chuyển khách cho người phụ trách",
  "crs.handoff_failed": "Chuyển khách cho người phụ trách thất bại",
  "lead.hot_detected": "Phát hiện khách tiềm năng nóng",
  "billing.checkout_created": "Tạo đơn thanh toán",
  "billing.order_paid": "Thanh toán thành công",
  "tenant.registered": "Đăng ký tài khoản mới",
  "tenant.updated": "Sửa thông tin tổ chức",
  "tenant.plan_activated": "Kích hoạt gói",
  "tenant.plan_expired": "Gói hết hạn",
  "tenant.upgrade_requested": "Yêu cầu nâng cấp gói",
  "operator.tenant_created": "Quản trị nền tảng tạo tài khoản thuê",
  "operator.tenant_deleted": "Quản trị nền tảng xóa tài khoản thuê",
  "operator.tenant_enabled": "Quản trị nền tảng bật hoặc khóa tài khoản thuê",
  "operator.tenant_tier_changed": "Quản trị nền tảng đổi gói",
  "operator.ai_skill_updated": "Quản trị nền tảng đổi hạn mức kỹ năng AI",
  "operator.impersonation_started": "Quản trị nền tảng xem với tư cách khách",
  "operator.impersonation_ended": "Quản trị nền tảng thoát xem với tư cách khách",
  "ops.alert_sent": "Gửi cảnh báo khẩn",
  "ops.alert_settings_updated": "Sửa cài đặt cảnh báo",
  "ops.industry_template_applied": "Áp dụng mẫu ngành",
  "aiva.mode_changed": "Đổi chế độ tích hợp AIVA",
  "aiva.outbox_requeued": "Gửi lại sự kiện AIVA",
  "aiva.live_acknowledged": "Chủ tài khoản xác nhận kết nối live",
  "aiva.live_paused": "Tạm dừng kết nối live",
  "aiva.live_global_paused": "Dừng kết nối live toàn hệ thống",
  "dashboard.show_demo": "Bật hoặc tắt hiện dữ liệu demo",
  "dashboard.weekly_email_toggled": "Bật hoặc tắt email tuần",
  "dashboard.weekly_value_email": "Gửi email giá trị tuần",
  "kpi.enabled": "Bật đo KPI",
  "kpi.groups_changed": "Đổi nhóm KPI",
  "kpi.threshold_changed": "Đổi ngưỡng KPI",
  "kpi.thresholds_approved": "Duyệt ngưỡng KPI",
  "gift_program.updated": "Sửa chương trình quà",
};
const auditLabel = (action) => AUDIT_ACTION[action] || "Hành động khác";
// Đối tượng bị tác động: "accounts.user #12" không nói gì với người dùng.
const AUDIT_MODEL = {
  "accounts.user": "người dùng", "accounts.tenant": "tài khoản tổ chức", "accounts.staffinvite": "lời mời",
  "zalo_channels.channel": "kênh Zalo", "contacts.contact": "liên hệ", "conversations.conversation": "hội thoại",
  "conversations.message": "tin nhắn", "zalo_groups.zalogroup": "nhóm Zalo", "ops.alertsettings": "cài đặt cảnh báo",
  "ops.urgentalert": "cảnh báo khẩn", "gifts.giftitem": "món quà", "knowledge.knowledgedocument": "tài liệu",
  "knowledge.knowledgesource": "nguồn tri thức",
};
function auditObject(e) {
  if (!e.model_name) return "";
  const name = AUDIT_MODEL[e.model_name.toLowerCase()];
  if (!name) return isPlatformStaff() ? e.model_name + (e.object_id ? " #" + e.object_id : "") : "";
  return name + (e.object_id ? " #" + e.object_id : "");
}
// Giá trị trong "changes" in ra cho người đọc, không in JSON thô.
function auditChangeText(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "có" : "không";
  if (Array.isArray(value)) return value.map(auditChangeText).join(", ");
  if (typeof value === "object") return Object.entries(value).map(([k, v]) => k + ": " + auditChangeText(v)).join(" · ");
  return String(value);
}
const AUDIT_FIELD = {
  role: "Vai", username: "Tên đăng nhập", email: "Email", is_active: "Đang hoạt động", name: "Tên",
  status: "Trạng thái", mode: "Chế độ", reason: "Lý do", tier: "Gói", phone: "Điện thoại", channel_id: "Kênh",
};

let auditQuery = "";
let auditGroup = "";

function auditRow(e) {
  const changes = e.changes && typeof e.changes === "object" ? Object.entries(e.changes) : [];
  const who = e.name || e.username;
  return h("article", { class: "card stack-tight audit-card", "data-action": e.action },
    h("div", { class: "row spread" },
      h("strong", { class: "grow ellipsis", text: auditLabel(e.action) }),
      h("span", { class: "muted small", text: fmtTime(e.timestamp) })),
    h("div", { class: "muted small ellipsis", text: [who ? "Người làm: " + who : "Hệ thống tự làm", auditObject(e)].filter(Boolean).join(" · ") }),
    isPlatformStaff() ? h("code", { class: "small muted", text: e.action }) : null,
    changes.length ? h("details", { class: "small" },
      h("summary", { text: "Chi tiết" }),
      h("dl", { class: "kv" }, changes.flatMap(([k, v]) => [h("dt", { text: AUDIT_FIELD[k] || k }), h("dd", { text: auditChangeText(v) })]))) : null);
}

async function viewSettingsAudit() {
  current = null;
  await page("Nhật ký hệ thống", async () => {
    const tabs = h("div", { class: "tabs", id: "audit-tabs", role: "group", "aria-label": "Lọc theo nhóm thao tác" }, Object.entries(AUDIT_GROUP).map(([key, name]) =>
      h("button", { class: "btn small", "aria-pressed": key === auditGroup ? "true" : "false", "data-group": key, text: name, onclick: () => { auditGroup = key; viewSettingsAudit(); } })));
    const list = await searchableList({
      key: "audit",
      placeholder: "Tìm theo người làm hoặc việc đã làm…",
      query: () => auditQuery,
      setQuery: (q) => { auditQuery = q; },
      url: (q) => "/api/audit-log/?page_size=30" + (auditGroup ? "&group=" + auditGroup : "") + (q ? "&q=" + encodeURIComponent(q) : ""),
      row: auditRow,
      emptyText: (q) => (q ? "Không có thao tác nào khớp “" + q + "”." : auditGroup ? "Chưa có thao tác nào thuộc nhóm “" + AUDIT_GROUP[auditGroup] + "”." : "Chưa có thao tác nào được ghi lại."),
    });
    return h("div", { class: "stack" },
      h("div", { class: "card stack" },
        h("h2", { text: "Ai đã làm gì" }),
        h("p", { class: "muted small", text: "Mỗi thao tác quan trọng trong tài khoản này đều được ghi lại: ai làm, lúc nào, đổi gì. Nhật ký chỉ đọc, không sửa và không xóa được — kể cả chủ tài khoản." }),
        tabs, list));
  });
}
