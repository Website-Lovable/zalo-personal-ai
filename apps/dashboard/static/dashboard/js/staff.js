/* Trợ lý Zalo AI admin UI — Nhân viên và Nhật ký hệ thống.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

// Every page of a list: a missing grant here would show a channel as "not allowed".
async function allRows(path) {
  const rows = [];
  let url = path + (path.includes("?") ? "&" : "?") + "page_size=200";
  while (url) {
    const data = await api(url);
    rows.push(...data.results);
    const next = data.next ? new URL(data.next, location.origin) : null;
    url = next ? next.pathname + next.search : null;
  }
  return rows;
}

// Team leads, staff and viewers only see conversations of the channels ticked here (plus the
// ones assigned to them). Owner and admin always see everything, so they get no list.
function channelAccess(user, channels, members) {
  if (can("admin", user.role)) return null;
  const granted = new Map(members.filter((m) => m.user === user.id).map((m) => [m.channel, m.id]));
  const status = h("p", { class: "muted small" });
  const describe = () => {
    status.textContent = granted.size ? "" : "Chưa được cấp kênh nào: người này chỉ thấy hội thoại và khách được giao riêng.";
    status.hidden = granted.size > 0;
  };
  describe();
  const boxes = channels.map((ch) => {
    const box = h("input", { type: "checkbox", checked: granted.has(ch.id) || null });
    box.addEventListener("change", async () => {
      box.disabled = true;
      try {
        if (box.checked) {
          const row = await api("/api/channel-members/", { method: "POST", body: { user: user.id, channel: ch.id } });
          granted.set(ch.id, row.id);
        } else {
          await api(`/api/channel-members/${granted.get(ch.id)}/`, { method: "DELETE" });
          granted.delete(ch.id);
        }
        toast("Đã cập nhật kênh được xem.");
      } catch (e) { toast(e.message, "error"); box.checked = granted.has(ch.id); }
      box.disabled = false;
      describe();
    });
    return h("label", { class: "row check-row" }, box, h("span", { text: ch.name }));
  });
  return h("fieldset", { class: "channel-access stack-tight" },
    h("legend", { class: "small", text: "Kênh được xem của " + personName(user) }),
    boxes.length ? boxes : h("p", { class: "muted small", text: "Chưa có kênh Zalo nào." }), status);
}

// --- Nhân viên ------------------------------------------------------------------------
// Roles a person can be given here. "Chủ tài khoản" is left out on purpose: ownership is not
// something to hand over from a dropdown.
const ASSIGNABLE_ROLES = ["admin", "team_lead", "staff", "viewer"];
// What each role may do, in the words a person uses — shown beside the role and inside the
// confirmation box, so nobody has to guess what "Trưởng nhóm" unlocks. These lines describe
// what the server enforces today (write_role / action_roles in the API views, can_decide in
// apps/permissions/services.py): change them together.
const ROLE_CAN = {
  owner: "Toàn quyền: đổi gói, thanh toán, thêm và xóa người dùng, mọi cài đặt.",
  admin: "Trả lời khách, duyệt mọi tin, sửa liên hệ và quy tắc trả lời, mời nhân viên. Không thanh toán, không đổi vai, không xóa người dùng.",
  team_lead: "Như Nhân viên, thêm: xem thống kê, nhóm Zalo và nạp tài liệu vào kho tri thức.",
  staff: "Xem hội thoại và khách để lại số ở kênh được cấp hoặc được giao, viết ghi chú nội bộ, duyệt tin của khách mình phụ trách. Không tự nhắn cho khách, không sửa cài đặt.",
  viewer: "Xem hội thoại và liên hệ ở kênh được cấp. Không viết ghi chú, không sửa cài đặt.",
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

function staffRow(u, after, access) {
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
    access,
    lock ? h("div", { class: "row" }, lock) : null,
    danger);
}

async function viewSettingsStaff() {
  current = null;
  await page("Nhân viên", async () => {
    const [plan, invites, channels, members] = await Promise.all([
      api("/api/plan/").catch(() => null),
      can("admin") ? api("/api/invites/") : Promise.resolve({ results: [] }),
      allRows("/api/channels/"),
      allRows("/api/channel-members/"),
    ]);
    const list = await searchableList({
      key: "staff",
      placeholder: "Tìm nhân viên theo tên hoặc email…",
      query: () => staffQuery,
      setQuery: (q) => { staffQuery = q; },
      url: (q) => "/api/users/" + (q ? "?search=" + encodeURIComponent(q) : ""),
      row: (u) => staffRow(u, viewSettingsStaff, channelAccess(u, channels, members)),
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
      // Only the owner may invite an admin (the server refuses it from anyone else).
      const role = select("inv_role", Object.fromEntries(ASSIGNABLE_ROLES.filter((r) => r !== "admin" || can("owner")).map((r) => [r, label("role", r)])), "staff");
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
  kenh: "Kênh & nhóm Zalo",
  tro_ly: "Trợ lý AI",
  tin_nhan: "Tin nhắn & duyệt",
  khach_hang: "Khách hàng",
  goi_thanh_toan: "Gói & thanh toán",
  he_thong: "Hệ thống",
};
// Mã hành động nói tiếng người. Mã chưa có ở đây hiện là "Hành động khác" (quản trị nền tảng
// thấy thêm mã gốc); test_staff_audit_api.py báo đỏ khi mã nguồn có mã mới mà thiếu tên.
const AUDIT_ACTION = {
  "user.created": "Tạo người dùng",
  "user.updated": "Sửa người dùng",
  "user.deleted": "Xóa người dùng",
  "user.profile_updated": "Sửa thông tin cá nhân",
  "user.invite_accepted": "Nhận lời mời và tạo tài khoản",
  "invite.deleted": "Thu hồi lời mời",
  "channel_member.added": "Giao kênh cho nhân viên",
  "channel_member.removed": "Thu hồi kênh của nhân viên",
  "auth.login": "Đăng nhập",
  "auth.login_failed": "Đăng nhập sai mật khẩu",
  "auth.logout": "Đăng xuất",
  "auth.password_changed": "Đổi mật khẩu",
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
  "channel.created": "Thêm kênh Zalo",
  "channel.updated": "Sửa kênh Zalo",
  "zalo_group.synced": "Đồng bộ nhóm Zalo",
  "zalo_group.enabled": "Bật trợ lý trong nhóm Zalo",
  "zalo_group.disabled": "Tắt trợ lý trong nhóm Zalo",
  "zalo_group.auto_send_enabled": "Bật tự động gửi trong nhóm Zalo",
  "zalo_group.auto_send_disabled": "Tắt tự động gửi trong nhóm Zalo",
  "zalo_group.draft_sent": "Duyệt và gửi tin vào nhóm Zalo",
  "zalo_group.draft_rejected": "Từ chối bản nháp nhóm Zalo",
  "ai_profile.updated": "Sửa hồ sơ trợ lý AI",
  "ai_style.updated": "Sửa giọng điệu trợ lý AI",
  "permission_rule.created": "Thêm quy tắc trả lời",
  "permission_rule.updated": "Sửa quy tắc trả lời",
  "permission_rule.deleted": "Xóa quy tắc trả lời",
  "memory.created": "Thêm ghi nhớ về khách",
  "memory.updated": "Sửa ghi nhớ về khách",
  "memory.deleted": "Xóa ghi nhớ về khách",
  "design.image_sent": "AI gửi ảnh thiết kế",
  "design.image_failed": "AI làm ảnh bị lỗi",
  "design.image_blocked": "Chặn ảnh có nội dung cấm",
  "design.image_over_limit": "Hết hạn mức ảnh trong ngày",
  "design.image_dropped": "Ảnh không gửi vì tin chữ không tự gửi",
  "music.song_sent": "AI gửi bài hát",
  "music.song_failed": "AI làm bài hát bị lỗi",
  "music.song_blocked": "Chặn bài hát có nội dung cấm",
  "music.song_over_limit": "Hết hạn mức bài hát trong ngày",
  "music.song_dropped": "Bài hát không gửi",
  "knowledge_source.created": "Thêm nguồn kho tri thức",
  "knowledge_source.updated": "Sửa nguồn kho tri thức",
  "knowledge_source.deleted": "Xóa nguồn kho tri thức",
  "knowledge_doc.updated": "Sửa tài liệu kho tri thức",
  "knowledge_doc.deleted": "Xóa tài liệu kho tri thức",
  "ai_control.updated": "Đổi cài đặt điều khiển AI",
  "ai_skill.updated": "Bật hoặc tắt kỹ năng AI",
  "ai_llm_config.updated": "Đổi kết nối AI riêng",
  "ai_llm_config.tested": "Kiểm tra kết nối AI riêng",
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
  "approval.created.draft": "Tạo bản nháp chờ duyệt",
  "approval.created.escalation": "Chuyển việc cho người xử lý",
  "approval.approved": "Duyệt bản nháp",
  "approval.modified": "Duyệt bản nháp có sửa",
  "owner_send.sent": "Chủ tài khoản đã tự gửi tin",
  "owner_send.dismissed": "Bỏ qua tin chờ chủ gửi",
  "conversation.updated": "Sửa cài đặt hội thoại",
  "conversation.takeover": "Người tiếp quản hội thoại",
  "approval.rejected": "Từ chối bản nháp",
  "approval.send_failed": "Gửi bản nháp đã duyệt thất bại",
  "conversation.note_added": "Thêm ghi chú hội thoại",
  "conversation.note_deleted": "Xóa ghi chú hội thoại",
  "conversation.takeover_auto": "AI tạm dừng vì có người nhắn tay",
  "conversation.takeover_released": "Trả hội thoại lại cho AI",
  "contact.created": "Thêm liên hệ",
  "contact.updated": "Sửa liên hệ",
  "contact.deleted": "Xóa liên hệ",
  "contact_group.created": "Tạo nhóm liên hệ",
  "contact_group.updated": "Sửa nhóm liên hệ",
  "contact_group.deleted": "Xóa nhóm liên hệ",
  "crs.lead_created": "Tạo khách mới bên phần mềm quản lý khách",
  "crs.lead_updated": "Cập nhật khách bên phần mềm quản lý khách",
  "contact.consent_changed": "Đổi trạng thái đồng ý liên hệ",
  "contact.crs_upserted": "Cập nhật khách sang phần mềm quản lý khách",
  "crs.lead_captured": "Ghi nhận khách để lại số",
  "crs.lead_held": "Giữ lại khách để lại số",
  "crs.lead_merged": "Gộp khách trùng",
  "crs.lead_push_failed": "Đẩy khách sang phần mềm quản lý khách thất bại",
  "crs.lead_retry": "Thử đẩy khách lại",
  "crs.leads_backfilled": "Tìm số điện thoại trong tin nhắn cũ",
  "lead_delivery.updated": "Đổi cài đặt chuyển khách mới",
  "lead_delivery.tested": "Gửi thử tới nơi nhận khách mới",
  "lead_api_key.created": "Tạo khóa API lấy khách",
  "lead_api_key.revoked": "Thu hồi khóa API lấy khách",
  "lead_api_key.used": "Công cụ ngoài lấy khách bằng khóa API",
  "crs.owner_notified": "Báo chủ tài khoản có khách mới",
  "crs.handoff_sent": "Chuyển khách cho người phụ trách",
  "crs.handoff_failed": "Chuyển khách cho người phụ trách thất bại",
  "lead.hot_detected": "Phát hiện khách tiềm năng nóng",
  "billing.checkout_created": "Tạo đơn thanh toán",
  "billing.order_paid": "Thanh toán thành công",
  "billing.order_failed": "Thanh toán không thành công",
  "tenant.registered": "Đăng ký tài khoản mới",
  "tenant.updated": "Sửa thông tin tổ chức",
  "tenant.plan_activated": "Kích hoạt gói",
  "tenant.plan_expired": "Gói hết hạn",
  "tenant.trial_started": "Bắt đầu dùng thử",
  "tenant.plan_granted": "Được tặng gói",
  "tenant.grant_revoked": "Thu hồi gói tặng",
  "billing.order_confirmed_manually": "Xác nhận thanh toán tay",
  "billing.payment_refunded": "Ghi hoàn tiền",
  "operator.platform_settings_changed": "Đổi cấu hình nền tảng",
  "affiliate.payee_saved": "Lưu hồ sơ nhận hoa hồng",
  "affiliate.commission_paid": "Chi hoa hồng",
  "affiliate.commission_voided": "Hủy hoa hồng",
  "affiliate.payout_exported": "Xuất bảng chi hoa hồng",
  "tenant.trial_ended": "Hết thời gian dùng thử",
  "tenant.ai_turn_limit_reached": "Hết lượt AI của gói tháng này",
  "tenant.free_period_ended": "Hết thời gian dùng miễn phí",
  "operator.plan_changed": "Quản trị đổi giá / quyền lợi gói",
  "tenant.upgrade_requested": "Yêu cầu nâng cấp gói",
  "operator.tenant_created": "Quản trị nền tảng tạo tài khoản thuê",
  "operator.tenant_deleted": "Quản trị nền tảng xóa tài khoản thuê",
  "operator.tenant_enabled": "Quản trị nền tảng mở lại tài khoản thuê",
  "operator.tenant_disabled": "Quản trị nền tảng khóa tài khoản thuê",
  "operator.tenant_tier_changed": "Quản trị nền tảng đổi gói",
  "operator.ai_skill_updated": "Quản trị nền tảng đổi hạn mức kỹ năng AI",
  "operator.impersonation_started": "Quản trị nền tảng xem với tư cách khách",
  "operator.impersonation_ended": "Quản trị nền tảng thoát xem với tư cách khách",
  "ops.alert_sent": "Gửi cảnh báo khẩn",
  "ops.alert_settings_updated": "Sửa cài đặt cảnh báo",
  "ops.industry_template_applied": "Áp dụng mẫu ngành",
  "aiva.mode_changed": "Đổi chế độ tích hợp AIVA",
  "aiva.outbox_requeued": "Gửi lại sự kiện AIVA",
  "aiva.live_activated": "Bật kết nối live",
  "aiva.live_resumed": "Mở lại kết nối live",
  "aiva.live_revoked": "Thu hồi xác nhận kết nối live",
  "aiva.live_global_resumed": "Mở lại kết nối live toàn hệ thống",
  "cluster.promoted": "Máy dự phòng lên phục vụ",
  "cluster.demoted": "Máy chủ lui về dự phòng",
  "cluster.restored": "Khôi phục dữ liệu từ bản sao lưu",
  "aiva.live_acknowledged": "Chủ tài khoản xác nhận kết nối live",
  "aiva.live_paused": "Tạm dừng kết nối live",
  "aiva.live_global_paused": "Dừng kết nối live toàn hệ thống",
  "dashboard.show_demo": "Bật hoặc tắt hiện dữ liệu demo",
  "dashboard.weekly_email_toggled": "Bật hoặc tắt email tuần",
  "dashboard.weekly_value_email": "Gửi email giá trị tuần",
  "kpi.enabled": "Bật đo KPI",
  "kpi.disabled": "Tắt đo KPI",
  "kpi.thresholds_provisional": "Đưa ngưỡng KPI về tạm tính",
  "kpi.groups_changed": "Đổi nhóm KPI",
  "kpi.threshold_changed": "Đổi ngưỡng KPI",
  "kpi.thresholds_approved": "Duyệt ngưỡng KPI",
  "gift_program.updated": "Sửa chương trình quà",
};
const auditLabel = (action) => AUDIT_ACTION[action] || "Hành động khác";
// Máy chủ chỉ biết mã ("channel.deleted"); người dùng gõ "xóa kênh". Gửi kèm các mã có tên
// tiếng Việt khớp từ khóa, gõ không dấu cũng được.
const foldText = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d").replace(/Đ/g, "D").toLowerCase();
const auditCodes = (q) => Object.keys(AUDIT_ACTION).filter((c) => foldText(AUDIT_ACTION[c]).includes(foldText(q)));
// Đối tượng bị tác động: "accounts.user #12" không nói gì với người dùng.
const AUDIT_MODEL = {
  "accounts.user": "người dùng", "accounts.tenant": "tài khoản tổ chức", "accounts.staffinvite": "lời mời",
  "zalo_channels.channel": "kênh Zalo", "contacts.contact": "liên hệ", "conversations.conversation": "hội thoại",
  "conversations.message": "tin nhắn", "zalo_groups.zalogroup": "nhóm Zalo", "ops.alertsettings": "cài đặt cảnh báo",
  "ops.urgentalert": "cảnh báo khẩn", "gifts.giftitem": "món quà", "knowledge.knowledgedoc": "tài liệu",
  "knowledge.knowledgesource": "nguồn tri thức", "contacts.contactgroup": "nhóm liên hệ",
  "permissions.approvalqueue": "bản nháp chờ duyệt", "permissions.permissionrule": "quy tắc trả lời",
  "conversations.pendingownersend": "tin chờ chủ gửi", "crs.crslead": "khách để lại số", "billing.paymentorder": "đơn thanh toán",
};
function auditObject(e) {
  if (!e.model_name) return "";
  const name = AUDIT_MODEL[e.model_name.toLowerCase()];
  if (!name) return isPlatformStaff() ? e.model_name + (e.object_id ? " #" + e.object_id : "") : "";
  return name + (e.object_id ? " #" + e.object_id : "");
}
// Giá trị trong "changes" in ra cho người đọc, không in JSON thô.
function auditChangeText(value, key) {
  if (key === "role" && L.role[value]) return L.role[value];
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
      h("dl", { class: "kv" }, changes.flatMap(([k, v]) => [h("dt", { text: AUDIT_FIELD[k] || k }), h("dd", { text: auditChangeText(v, k) })]))) : null);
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
      url: (q) => "/api/audit-log/?page_size=30" + (auditGroup ? "&group=" + auditGroup : "") + (q ? "&q=" + encodeURIComponent(q) + "&codes=" + auditCodes(q).join(",") : ""),
      row: auditRow,
      emptyText: (q) => (q ? "Không có thao tác nào khớp “" + q + "”." : auditGroup ? "Chưa có thao tác nào thuộc nhóm “" + AUDIT_GROUP[auditGroup] + "”." : "Chưa có thao tác nào được ghi lại."),
    });
    return h("div", { class: "stack" },
      h("div", { class: "card stack" },
        h("h2", { text: "Ai đã làm gì" }),
        h("p", { class: "muted small", text: "Mỗi thao tác quan trọng trong tài khoản này đều được ghi lại: ai làm, lúc nào, đổi gì. Nhật ký chỉ để xem: trong ứng dụng không ai sửa hay xóa được, kể cả chủ tài khoản." }),
        tabs, list));
  });
}
