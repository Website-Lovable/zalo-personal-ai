/* Zalova admin UI — "Chuyển khách mới": email, CRS riêng (webhook) và khóa API để công cụ
 * của khách tự lấy danh sách. Classic script (no build step): top-level names are shared with
 * the other UI files, which load in order from app.html; app.js loads last. */
"use strict";

function leadCheckbox(id, text, checked, note, disabled) {
  return h("label", { class: "row check-row" },
    h("input", { type: "checkbox", id, checked: checked ? true : null, disabled: disabled ? true : null }),
    h("span", { class: "grow" }, h("span", { text }), note ? h("span", { class: "muted small block-note", text: note }) : null));
}

async function viewLeadDelivery() {
  current = null;
  if (!can("admin")) { location.hash = "#/settings"; return; }
  await page("Chuyển khách mới", async () => {
    const owner = can("owner");
    const cfg = await api("/api/lead-delivery/");
    return h("div", { class: "stack" },
      h("p", { class: "muted small", text: "Khách để lại số điện thoại luôn được lưu ở mục “Khách để lại số”. Chọn thêm nơi nhận bên dưới." }),
      owner ? null : h("div", { class: "banner info", text: "Chỉ Chủ tài khoản đổi được phần này." }),
      leadDeliveryForm(cfg, !owner),
      owner ? await leadApiKeys() : null);
  });
}

function leadDeliveryForm(cfg, ro) {
  const emails = h("input", { id: "lead-emails", value: cfg.email_recipients, disabled: ro ? true : null,
    placeholder: cfg.default_emails.length ? "Để trống: gửi tới " + cfg.default_emails.join(", ") : "vi.du@congty.vn" });
  const url = h("input", { id: "lead-webhook-url", type: "url", value: cfg.webhook_url, placeholder: "https://…", disabled: ro ? true : null });
  const secret = h("input", { id: "lead-webhook-secret", type: "password", autocomplete: "new-password", disabled: ro ? true : null,
    placeholder: cfg.has_webhook_secret ? "Đã lưu. Để trống nếu không đổi" : "Không bắt buộc" });
  const email = leadCheckbox("lead-email-on", "Báo qua email khi có khách mới", cfg.email_enabled,
    cfg.zalo_notice ? "Bạn đang nhận báo qua Zalo: email chỉ gửi khi Zalo không gửi được." : null, ro);

  const crs = cfg.managed
    ? h("div", { class: "banner ok", text: "Phần mềm quản lý khách đã được quản trị nền tảng nối sẵn cho tài khoản này." })
    : h("div", { class: "stack-tight" },
      cfg.crs_available ? null : h("div", { class: "banner warn", text: "Kết nối CRS chưa mở trên hệ thống. Liên hệ hỗ trợ để bật." }),
      leadCheckbox("lead-webhook-on", "Gửi khách mới sang phần mềm quản lý khách (CRS) của bạn", cfg.webhook_enabled,
        "Mỗi khách mới được gửi ngay tới địa chỉ nhận dữ liệu (webhook) của CRS, Google Sheets, n8n, Make…", ro || !cfg.crs_available),
      field("Địa chỉ nhận dữ liệu (webhook)", url),
      field("Mã bí mật để CRS kiểm chữ ký", secret));

  const form = h("form", { class: "card stack" },
    h("h3", { text: "Email" }), email, field("Email nhận (nhiều địa chỉ cách nhau bằng dấu phẩy)", emails),
    h("h3", { text: "Phần mềm quản lý khách (CRS)" }), crs);
  if (ro) return form;

  const save = h("button", { type: "submit", class: "btn primary", text: "Lưu" });
  const test = (target, text) => h("button", { type: "button", class: "btn", text, onclick: async (ev) => {
    ev.target.disabled = true;
    try {
      const r = await api("/api/lead-delivery/test/", { method: "POST", body: { target } });
      toast(r.detail, r.ok ? "ok" : "error");
    } catch (e) { toast(e.message, "error"); }
    ev.target.disabled = false;
  } });
  form.append(h("div", { class: "row wrap" }, save, test("email", "Gửi email thử"), cfg.managed ? null : test("webhook", "Gửi thử sang CRS")),
    h("p", { class: "muted small", text: "Bấm Lưu trước rồi mới gửi thử." }));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    save.disabled = true;
    const on = form.querySelector("#lead-webhook-on");
    try {
      await api("/api/lead-delivery/", { method: "PUT", body: {
        email_enabled: form.querySelector("#lead-email-on").checked, email_recipients: emails.value,
        webhook_enabled: !!(on && on.checked), webhook_url: url.value.trim(), webhook_secret: secret.value,
      } });
      toast("Đã lưu.");
      refreshPage();
    } catch (err) { toast(err.message, "error"); save.disabled = false; }
  });
  return form;
}

async function leadApiKeys() {
  const res = await api("/api/lead-api-keys/");
  const keys = Array.isArray(res) ? res : res.results || [];
  const shown = h("div", { class: "stack-tight", id: "lead-new-key" });
  const base = location.origin + "/api/v1/leads/";

  const create = h("button", { type: "button", class: "btn primary", text: "+ Tạo khóa API", onclick: async () => {
    const name = await askText("Đặt tên cho khóa (ví dụ: Trợ lý AI của tôi):", "", { okText: "Tạo khóa" });
    if (!name || !name.trim()) return;
    try {
      const made = await api("/api/lead-api-keys/", { method: "POST", body: { name: name.trim() } });
      const value = h("input", { id: "lead-key-value", class: "mono", readonly: true, value: made.key });
      shown.replaceChildren(
        h("div", { class: "banner warn", text: "Chép khóa ngay: khóa chỉ hiện một lần." }),
        field("Khóa mới", value),
        h("button", { type: "button", class: "btn small", text: "Chép khóa", onclick: async () => {
          try { await navigator.clipboard.writeText(made.key); toast("Đã chép khóa."); }
          catch (e) { value.select(); toast("Hãy chọn khóa và chép tay.", "error"); }
        } }));
    } catch (e) { toast(e.message, "error"); }
  } });

  const rows = keys.map((k) => h("div", { class: "row" },
    h("div", { class: "grow" }, h("strong", { text: k.name }),
      h("div", { class: "muted small", text: k.prefix + "… · " + (k.last_used_at ? "dùng lần cuối " + fmtTime(k.last_used_at) : "chưa dùng") })),
    h("button", { type: "button", class: "btn small danger", text: "Thu hồi", onclick: async () => {
      if (!(await askConfirm("Thu hồi khóa “" + k.name + "”?\n\nCông cụ đang dùng khóa này sẽ không lấy được dữ liệu nữa."))) return;
      try { await api(`/api/lead-api-keys/${k.id}/`, { method: "DELETE" }); toast("Đã thu hồi khóa."); refreshPage(); }
      catch (e) { toast(e.message, "error"); }
    } })));

  return h("div", { class: "card stack" },
    h("h3", { text: "Cổng API cho công cụ AI của bạn" }),
    h("p", { class: "muted small", text: "Công cụ AI, n8n, Make hoặc phần mềm của bạn dùng khóa này để tự lấy danh sách khách để lại số. Khóa chỉ đọc, không gửi được tin nhắn." }),
    h("dl", { class: "kv" },
      h("dt", { text: "Địa chỉ" }), h("dd", { class: "mono", text: "GET " + base }),
      h("dt", { text: "Khóa đặt ở header" }), h("dd", { class: "mono", text: "Authorization: Bearer <khóa>" }),
      h("dt", { text: "Chỉ lấy khách mới" }), h("dd", { class: "mono", text: "?after_id=<next_after_id lần trước>" }),
      h("dt", { text: "Xem một khách kèm đoạn chat" }), h("dd", { class: "mono", text: "GET " + base + "<id>/" })),
    rows.length ? h("div", { class: "stack-tight" }, rows) : h("p", { class: "muted small", text: "Chưa có khóa nào." }),
    create, shown,
    h("p", { class: "muted small", text: "Muốn AI của Zalova trả lời bằng khóa AI riêng của bạn? Vào Cài đặt → Trợ lý AI → Kết nối AI riêng." }));
}
