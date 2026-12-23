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
    h("legend", { class: "small", text: "Kênh được xem của " + user.username }),
    boxes.length ? boxes : h("p", { class: "muted small", text: "Chưa có kênh Zalo nào." }), status);
}

async function viewSettingsStaff() {
  current = null;
  await page("Nhân viên", async () => {
    const [users, invites, channels, members] = await Promise.all([
      api("/api/users/"), api("/api/invites/"), allRows("/api/channels/"), allRows("/api/channel-members/")]);
    const staffRoles = ["team_lead", "staff", "viewer"];
    const userRows = users.results.map((u) => {
      const roleSelect = can("owner") && u.role !== "owner" ? select("role_" + u.id, Object.fromEntries(staffRoles.map((r) => [r, label("role", r)])), u.role) : null;
      if (roleSelect) roleSelect.addEventListener("change", async () => {
        try { await api(`/api/users/${u.id}/`, { method: "PATCH", body: { role: roleSelect.value } }); toast("Đã cập nhật vai trò."); } catch (e) { toast(e.message, "error"); roleSelect.value = u.role; }
      });
      const row = h("div", { class: "row small" },
        h("strong", { class: "grow", text: u.username }),
        u.email ? h("span", { class: "muted small", text: u.email }) : null,
        roleSelect || chip(label("role", u.role)),
        u.is_active ? null : chip("Đã khóa", "danger"),
        deleteUserButton(u, viewSettingsStaff));
      return h("div", { class: "card flat stack-tight" }, row, channelAccess(u, channels, members));
    });
    const inviteRows = invites.results.map((inv) => h("div", { class: "row small" },
      h("span", { class: "grow", text: inv.email || "(chưa gắn email)" }),
      chip(label("role", inv.role)),
      inv.is_valid ? chip("Còn hiệu lực", "ok") : chip("Đã dùng / hết hạn"),
      h("span", { class: "muted small", text: fmtTime(inv.expires_at) }),
      can("admin") && inv.is_valid ? h("button", { class: "btn small", onclick: () => { navigator.clipboard.writeText(inv.invite_url || "").then(() => toast("Đã copy link mời.")); }, text: "Copy link" }) : null,
      can("admin") ? h("button", { class: "btn small ghost", onclick: async () => { if (!await askConfirm("Xóa lời mời này?")) return; try { await api(`/api/invites/${inv.id}/`, { method: "DELETE" }); viewSettingsStaff(); } catch (e) { toast(e.message, "error"); } }, text: "Xóa" }) : null));
    let createInvite = null;
    if (can("admin")) {
      const email = h("input", { id: "inv_email", type: "email", placeholder: "email@domain.com (không bắt buộc)" });
      const role = select("inv_role", { staff: "Nhân viên", team_lead: "Trưởng nhóm", viewer: "Chỉ xem" }, "staff");
      const btn = h("button", { class: "btn primary block", text: "Tạo link mời" });
      btn.addEventListener("click", async () => {
        try {
          const inv = await api("/api/invites/", { method: "POST", body: { email: email.value.trim(), role: role.value } });
          await navigator.clipboard.writeText(inv.invite_url || "").catch(() => {});
          toast("Đã tạo và copy link mời."); viewSettingsStaff();
        } catch (e) { toast(e.message, "error"); }
      });
      createInvite = h("div", { class: "card" }, h("h2", { text: "Mời nhân viên mới" }), field("Email (tùy chọn)", email), field("Vai trò", role), btn);
    }
    return h("div", { class: "stack" },
      h("div", { class: "card" }, h("h2", { text: "Người dùng hiện tại" }), userRows.length ? h("div", { class: "list" }, userRows) : empty("Chưa có người dùng.")),
      invites.results.length ? h("div", { class: "card" }, h("h2", { text: "Link mời đã tạo" }), h("div", { class: "stack" }, inviteRows)) : null,
      createInvite);
  });
}

async function viewSettingsAudit() {
  current = null;
  await page("Nhật ký hệ thống", async () => {
    const data = await api("/api/audit-log/?page_size=50");
    const rows = data.results.map((e) => h("tr", {},
      h("td", { class: "small muted", text: fmtTime(e.timestamp) }),
      h("td", {}, h("code", { class: "small", text: e.action })),
      h("td", { class: "small", text: e.username || "—" }),
      h("td", { class: "small muted", text: e.model_name + (e.object_id ? " #" + e.object_id : "") })));
    const table = h("div", { class: "table-wrap" }, h("table", { class: "simple" },
      h("thead", {}, h("tr", {}, ["Thời gian", "Hành động", "Người dùng", "Đối tượng"].map((t) => h("th", { text: t })))),
      h("tbody", {}, rows)));
    return h("div", { class: "stack" },
      h("div", { class: "card" }, h("h2", { text: "Lịch sử thao tác (50 mới nhất)" }), rows.length ? table : empty("Chưa có nhật ký.")));
  });
}
