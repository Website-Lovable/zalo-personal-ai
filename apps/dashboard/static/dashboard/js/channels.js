/* Trợ lý Zalo AI admin UI — Kênh Zalo: channel list, per-channel AI role, connect wizard (QR / OA / Bot).
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

// Channels --------------------------------------------------------------------------
async function viewChannels() {
  current = { live: (ev) => { if (ev.type === "channel.updated") viewChannels(); } };
  // Back from the Zalo OA consent page: the server redirects to #/channels?status=...&message=...
  const back = new URLSearchParams((location.hash.split("?")[1]) || "");
  if (back.get("message")) {
    toast(back.get("message"), back.get("status") === "success" ? "" : "error");
    history.replaceState(null, "", "#/channels");
  }
  await page("Kênh Zalo", async () => {
    // Đợt A: the status chip comes from the same source as Sức khỏe hệ thống, so the two
    // pages can never disagree about one channel. Health is best-effort: if it cannot be
    // read, fall back to the stored status below.
    const [data, health] = await Promise.all([
      api("/api/channels/"),
      can("admin") ? api("/api/ops/health/").catch(() => null) : Promise.resolve(null),
    ]);
    const healthOf = {};
    for (const r of ((health || {}).channels || {}).items || []) healthOf[r.id] = r;
    const addBtn = can("owner") ? h("a", { class: "btn primary block", href: "#/channels/connect", text: "+ Kết nối kênh Zalo" }) : null;
    if (!data.results.length) {
      return h("div", { class: "stack" },
        empty(can("owner") ? "Chưa có kênh nào. Bấm nút bên dưới để kết nối số Zalo, Zalo OA hoặc Zalo Bot của bạn." : "Chưa có kênh nào. Chủ tài khoản cần kết nối kênh Zalo."),
        addBtn);
    }
    return h("div", { class: "stack" }, addBtn, h("div", { class: "list" }, data.results.map((ch) => {
      const hr = healthOf[ch.id];
      // Never say "Hoạt động" for a channel that has not actually connected to Zalo yet.
      const neverConnected = ch.status === "active" && !ch.connected_at;
      const statusText = hr ? hr.headline : neverConnected ? "Chưa kết nối"
        : ch.status === "active" ? "Đang chạy" : label("channel_status", ch.status);
      const statusKind = hr ? hr.headline_kind
        : neverConnected ? "warn"
        : { active: "ok", restricted: "danger", paused: "warn" }[ch.status] || "";
      const personal = ch.channel_type === "zalo_personal";
      const stopped = ch.status === "restricted" || ch.status === "paused";
      // The stored Zalo session no longer works: "resume" cannot help, only a new QR login.
      const sessionExpired = personal && ch.status === "restricted" && /session_expired/.test(ch.last_error || "");
      // Personal channel stopped by itself (restriction sign) or by the emergency stop: only
      // the owner may run it again, after checking the Zalo account on the phone.
      const resumePersonal = async () => {
        const reviewed = ch.status === "restricted";
        const question = reviewed
          ? "Kênh đã tự dừng vì có dấu hiệu bị hạn chế (" + (ch.last_error || "") + ").\n\nAnh/chị đã mở Zalo trên điện thoại và thấy tài khoản vẫn bình thường (không bị khóa, không có cảnh báo)? Bấm OK để chạy lại kênh."
          : "Chạy lại kênh này?";
        if (!await askConfirm(question)) return;
        try {
          await api(`/api/personal-channels/${ch.id}/resume/`, { method: "POST", body: { restriction_reviewed: reviewed } });
          toast("Đã chạy lại kênh. Hệ thống sẽ nối lại phiên Zalo trong ít giây.");
          viewChannels();
        } catch (e) { toast(e.message, "error"); }
      };
      // Owner only. The server stops the Zalo session first, then archives the channel:
      // it no longer counts toward the plan, history (conversations, contacts) is kept.
      const removeChannel = async () => {
        const neverConnected = ch.status === "disconnected" && !ch.connected_at;
        const msg = `Xóa kênh “${ch.name}”?\n\n` +
          (neverConnected ? "" : "Phiên Zalo của kênh sẽ bị dừng ngay, AI không nhận/gửi tin trên kênh này nữa.\n") +
          "Kênh không còn tính vào giới hạn gói. Hội thoại và liên hệ cũ vẫn được lưu.";
        if (!await askConfirm(msg)) return;
        if (!neverConnected) {
          const typed = await askText(`Để chắc chắn, gõ lại đúng tên kênh: ${ch.name}`, "");
          if (typed === null) return;
          if (typed.trim() !== ch.name.trim()) { toast("Tên kênh không khớp, chưa xóa.", "error"); return; }
        }
        try { await api(`/api/channels/${ch.id}/`, { method: "DELETE" }); toast("Đã xóa kênh."); viewChannels(); }
        catch (e) { toast(e.message, "error"); }
      };
      const stopPersonal = async () => {
        if (!await askConfirm(`Dừng khẩn cấp kênh “${ch.name}”?\n\nAI ngừng nhận và gửi tin trên kênh này ngay. Chỉ chủ tài khoản chạy lại được.`, { danger: true, okText: "Dừng kênh" })) return;
        const reason = await askText("Lý do dừng khẩn cấp kênh này (có thể để trống):", "");
        if (reason === null) return;
        try { await api(`/api/personal-channels/${ch.id}/emergency-stop/`, { method: "POST", body: { reason } }); toast("Đã dừng kênh."); viewChannels(); }
        catch (e) { toast(e.message, "error"); }
      };
      // Logging this channel in would kick the channel that runs the nick now: ask first.
      const askBeforeTakingOver = async (ev) => {
        if (!ch.same_nick_channel) return;
        ev.preventDefault();
        const href = ev.currentTarget.getAttribute("href");
        if (await askConfirm(`Kênh “${ch.same_nick_channel}” đang chạy nick này và sẽ bị đá ra. Vẫn chuyển nick sang kênh “${ch.name}”?`, { danger: true, okText: "Chuyển nick" })) location.hash = href;
      };
      return h("article", { class: "card stack" },
        h("div", { class: "row" }, h("strong", { class: "grow ellipsis", text: ch.name }), chip(label("channel_type", ch.channel_type), "info"), originChip(ch.data_origin)),
        personal ? h("div", { class: "row small channel-identity" }, roleChip(ch.identity), h("span", { class: "muted", text: nickText(ch.identity) || "Chưa có số điện thoại" })) : null,
        h("div", { class: "row small" }, chip(statusText, statusKind, { id: "status-chip-" + ch.id }), can("admin") ? null : chip(label("mode", ch.mode)), ch.channel_type === "zalo_personal" ? chip(ch.risk_acknowledged ? "Đã xác nhận rủi ro" : "Chưa xác nhận rủi ro", ch.risk_acknowledged ? "" : "warn") : null),
        // Same sentence the Sức khỏe page shows, so the owner reads one story, not two.
        hr && hr.problem && hr.level !== "ok" ? h("div", { class: "banner " + (hr.level === "bad" ? "danger" : "warn") + " small", id: "health-note-" + ch.id },
          h("span", { class: "grow", text: hr.problem }), hr.fix_href ? h("a", { class: "btn small", href: hr.fix_href, text: hr.fix || "Xem cách sửa" }) : null) : null,
        ch.same_nick_channel ? h("div", { class: "banner warn small", id: "same-nick-" + ch.id, text: `Nick Zalo này đang chạy ở kênh “${ch.same_nick_channel}”. Một nick chỉ chạy được trên một kênh: quét mã QR ở đây sẽ làm kênh đó bị đá ra. Nên xóa kênh này (mục “Thao tác nguy hiểm” bên dưới).` }) : null,
        ch.last_error ? h("div", { class: "banner danger small", text: sessionExpired ? "Phiên đăng nhập Zalo đã hết hạn (Zalo đã đăng xuất, thường do số này mở Zalo Web/PC ở nơi khác). AI không nhận được tin nhắn cho tới khi chủ tài khoản bấm “Quét lại mã QR”." : ch.last_error }) : null,
        can("admin") ? aiModeSwitch(ch, stopped) : null,
        h("div", { class: "row small muted" }, h("span", { text: "Kết nối: " + fmtTime(ch.connected_at) })),
        h("div", { class: "row small" }, h("span", { class: "muted", text: "AI nói với vai trò: " }), h("span", { text: label("channel_speak_as", (ch.config || {}).speak_as || "") + ((ch.config || {}).assistant_name ? " · " + ch.config.assistant_name : "") })),
        can("admin") ? personaEditor(ch) : null,
        can("admin") ? h("div", { class: "row" },
          personal && stopped && can("owner") && !sessionExpired ? h("button", { class: "btn small primary", onclick: resumePersonal, text: "Chạy lại kênh" }) : null,
          personal && stopped && can("owner") ? h("a", { class: "btn small" + (sessionExpired ? " primary" : ""), href: `#/channels/${ch.id}/connect`, onclick: askBeforeTakingOver, text: "Quét lại mã QR" }) : null,
          ch.status === "disconnected" && can("owner") ? h("a", { class: "btn small" + (ch.same_nick_channel ? "" : " primary"), href: `#/channels/${ch.id}/connect`, onclick: askBeforeTakingOver, text: "Kết nối" }) : null) : null,
        // Dangerous actions live apart from the everyday buttons, behind a fold, and each asks twice.
        can("admin") && ((personal && ch.status === "active") || can("owner")) ? h("details", { class: "danger-zone small" },
          h("summary", { text: "Thao tác nguy hiểm" }),
          h("div", { class: "row" },
            personal && ch.status === "active" ? h("button", { class: "btn small danger", onclick: stopPersonal, text: "Dừng khẩn cấp kênh" }) : null,
            can("owner") ? h("button", { class: "btn small ghost danger-text", onclick: removeChannel, text: "Xóa kênh" }) : null)) : null);
    })));
  });
}

// What the AI does on this one channel. "Tắt AI" is for the owner's own account: another
// channel (or several) does the answering, and the owner switches this one on when needed.
const AI_MODES = [
  ["off", "Tắt AI", "AI không trả lời, không soạn nháp, không lên tiếng trong nhóm. Tin nhắn vẫn được nhận và lưu ở Hội thoại."],
  ["assist", "Soạn nháp", "AI chỉ soạn sẵn câu trả lời, bạn xem rồi tự gửi trong Zalo."],
  ["auto", "Tự trả lời", "AI tự trả lời khách, trừ những tin cần bạn duyệt."],
];
function aiModeSwitch(ch, stopped) {
  const now = AI_MODES.find((m) => m[0] === ch.mode) || AI_MODES[0];
  // Same rule as the server: an admin may switch the AI off, only the owner back on.
  const locked = ch.mode === "off" && !can("owner");
  const choose = async (mode) => {
    if (mode === ch.mode) return;
    if (mode === "auto" && !await askConfirm(`Cho AI tự trả lời trên kênh “${ch.name}”?\n\nAI sẽ nhắn thẳng cho người nhắn tới kênh này, cho tới khi bạn tắt.`, { okText: "Bật tự trả lời" })) return;
    try {
      await api(`/api/channels/${ch.id}/`, { method: "PATCH", body: { mode } });
      toast(mode === "off" ? "Đã tắt AI trên kênh này." : mode === "auto" ? "Đã bật: AI tự trả lời." : "Đã bật: AI chỉ soạn nháp.");
      viewChannels();
    } catch (e) { toast(e.message, "error"); }
  };
  return h("div", { class: "ai-mode", id: "ai-mode-" + ch.id },
    h("div", { class: "ai-mode-options", role: "group", "aria-label": "Chế độ AI của kênh " + ch.name },
      AI_MODES.map(([mode, text]) => h("button", {
        type: "button", class: "ai-mode-btn " + mode, "aria-pressed": String(mode === ch.mode),
        disabled: locked && mode !== "off" ? true : null, onclick: () => choose(mode), text,
      }))),
    h("p", { class: "muted small", text: now[2]
      + (locked ? " Chỉ chủ tài khoản bật lại được." : "")
      + (stopped ? " Kênh đang dừng nên lựa chọn này có hiệu lực khi kênh chạy lại." : "") }));
}

// Per-channel AI role: the owner's own account answers as the owner, a second account
// added to consult customers introduces itself by name ("Tôi là AI - Trợ lý Thầy Sơn").
function personaEditor(ch) {
  const cfg = ch.config || {};
  const role = h("select", {}, Object.entries(L.channel_speak_as).map(([v, t]) => h("option", { value: v, selected: v === (cfg.speak_as || "") ? true : null, text: t })));
  const name = h("input", { value: cfg.assistant_name || "", maxlength: 100, placeholder: "Ví dụ: AI - Trợ lý Thầy Sơn" });
  const phone = h("input", { value: "", inputmode: "tel", maxlength: 20, placeholder: (ch.identity && ch.identity.phone_masked) || "Ví dụ: 0983581369" });
  const save = async () => {
    try {
      const body = { speak_as: role.value, assistant_name: name.value.trim() };
      if (phone.value.trim()) body.account_phone = phone.value.trim();
      await api(`/api/channels/${ch.id}/persona/`, { method: "PATCH", body });
      toast("Đã lưu vai trò AI cho kênh này.");
      viewChannels();
    } catch (e) { toast(e.message, "error"); }
  };
  return h("details", { class: "small" }, h("summary", { text: "Đổi vai trò AI trên kênh này" }),
    h("div", { class: "stack" },
      h("div", { class: "field" }, h("label", { text: "AI trả lời với vai trò" }), role),
      h("div", { class: "field" }, h("label", { text: "Tên trợ lý trên kênh này (để trống = theo cài đặt chung)" }), name),
      ch.channel_type === "zalo_personal" ? h("div", { class: "field" }, h("label", { text: "Số điện thoại của nick này (chỉ hiện dạng che, để trống = giữ nguyên)" }), phone) : null,
      h("p", { class: "muted small", text: "Trợ lý tư vấn khách: lần đầu xưng \"Tôi\", gọi \"Anh/Chị\" và tự giới thiệu bằng tên trợ lý; sau đó xưng Em/Anh/Cháu/Tôi theo ngữ cảnh và tên lưu trong danh bạ." }),
      h("button", { class: "btn small primary", onclick: save, text: "Lưu" })));
}


// Connect a Zalo channel (owner): pick the type, then QR (personal), OA consent or Bot token.
const CONNECT_TYPES = [
  ["zalo_personal", "Zalo cá nhân", "Dùng số Zalo của bạn. Đăng nhập bằng cách quét mã QR trên điện thoại, không cần nhập số điện thoại hay mật khẩu."],
  ["zalo_oa", "Zalo OA", "Trang Zalo Official Account của doanh nghiệp. Đăng nhập Zalo bằng tài khoản quản trị OA để cấp quyền."],
  ["zalo_bot", "Zalo Bot", "Bot tạo trên Zalo Bot Platform. Dán mã token của bot."],
];
let loginPoll = null;
function stopLoginPoll() { if (loginPoll) { clearTimeout(loginPoll); loginPoll = null; } }

async function viewChannelConnect(id) {
  current = null;
  stopLoginPoll();
  if (!can("owner")) {
    await page("Kết nối kênh Zalo", async () => empty("Chỉ Chủ tài khoản mới kết nối được kênh Zalo."));
    return;
  }
  const backLink = h("a", { class: "btn small ghost", href: "#/channels", text: "← Danh sách kênh" });
  if (!id) {
    await page("Kết nối kênh Zalo", async () => {
      let chosen = "zalo_personal";
      const name = h("input", { id: "ch_name", maxlength: "255", placeholder: "VD: Zalo bán hàng Công ty ABC" });
      const options = CONNECT_TYPES.map(([value, title, desc]) => {
        const radio = h("input", { type: "radio", name: "ch_type", value, checked: value === chosen ? true : null });
        radio.addEventListener("change", () => { chosen = value; });
        return h("label", { class: "card flat check choice" }, radio, h("span", { class: "grow" }, h("strong", { text: title }), h("span", { class: "muted small choice-desc", text: desc })));
      });
      const btn = h("button", { class: "btn primary block", text: "Tiếp tục" });
      btn.addEventListener("click", async () => {
        const label_ = CONNECT_TYPES.find((t) => t[0] === chosen)[1];
        btn.disabled = true;
        try {
          const ch = await api("/api/channels/", { method: "POST", body: { channel_type: chosen, name: name.value.trim() || label_, mode: "assist" } });
          location.hash = `#/channels/${ch.id}/connect`;
        } catch (e) { toast(e.message, "error"); btn.disabled = false; }
      });
      return h("div", { class: "stack" }, backLink,
        h("div", { class: "card stack" }, h("h2", { text: "1. Chọn loại kênh" }), ...options),
        h("div", { class: "card stack" }, h("h2", { text: "2. Đặt tên kênh" }), field("Tên kênh (để phân biệt khi có nhiều kênh)", name), btn));
    });
    return;
  }
  await page("Kết nối kênh Zalo", async () => {
    const ch = await api(`/api/channels/${id}/`);
    const head = h("div", { class: "card" }, h("div", { class: "row" }, h("strong", { class: "grow ellipsis", text: ch.name }), chip(label("channel_type", ch.channel_type), "info"), chip(label("channel_status", ch.status))));
    let body;
    if (ch.channel_type === "zalo_personal") body = await connectPersonal(ch);
    else if (ch.channel_type === "zalo_oa") body = connectOA(ch);
    else body = connectBot(ch);
    return h("div", { class: "stack" }, backLink, head, body);
  });
}

async function connectPersonal(ch) {
  if (!ch.risk_acknowledged) {
    const stmt = await api(`/api/channels/${ch.id}/risk-statement/`);
    const fullName = h("input", { id: "risk_name", maxlength: "255", placeholder: "Họ và tên chủ tài khoản Zalo" });
    const agree = h("input", { type: "checkbox", id: "risk_agree" });
    const btn = h("button", { class: "btn primary block", text: "Ký xác nhận" });
    btn.addEventListener("click", async () => {
      if (!agree.checked || !fullName.value.trim()) { toast("Hãy đánh dấu đồng ý và nhập họ tên.", "error"); return; }
      btn.disabled = true;
      try {
        await api(`/api/channels/${ch.id}/acknowledge-risk/`, { method: "POST", body: { full_name: fullName.value.trim(), statement_version: stmt.statement_version, accepted: true } });
        toast("Đã ghi nhận xác nhận rủi ro.");
        viewChannelConnect(String(ch.id));
      } catch (e) { toast(e.message, "error"); btn.disabled = false; }
    });
    return h("div", { class: "card stack" },
      h("h2", { text: "Bước 1: Xác nhận rủi ro" }),
      h("p", { class: "muted small", text: "Zalo cá nhân không có API chính thức. Hãy đọc kỹ và ký xác nhận trước khi đăng nhập." }),
      h("div", { class: "banner warn small prewrap", text: stmt.statement_text }),
      h("label", { class: "check", for: "risk_agree" }, agree, h("span", { text: "Tôi là chủ tài khoản Zalo này, đã đọc và đồng ý với nội dung trên." })),
      field("Họ và tên (ký xác nhận)", fullName), btn);
  }
  const box = h("div", { class: "stack" });
  const startBtn = h("button", { class: "btn primary block", text: ch.status === "active" ? "Đăng nhập lại bằng mã QR" : "Tạo mã QR để đăng nhập" });
  const startLogin = async () => {
    stopLoginPoll();
    startBtn.disabled = true;
    try {
      const qr = await api(`/api/personal-channels/${ch.id}/login/start/`, { method: "POST" });
      const status = h("p", { class: "small", text: "Đang chờ quét mã…" });
      box.replaceChildren(
        h("img", { src: qr.qr_image, alt: "Mã QR đăng nhập Zalo", class: "qr-image", width: "240", height: "240" }),
        h("ol", { class: "small" },
          h("li", { text: "Mở ứng dụng Zalo trên điện thoại của chủ tài khoản." }),
          h("li", { text: "Bấm biểu tượng quét mã QR (góc trên bên phải) và quét mã này." }),
          h("li", { text: "Bấm Đăng nhập trên điện thoại để xác nhận." })),
        h("p", { class: "muted small", text: "Mã hết hạn lúc " + fmtTime(qr.expires_at) + "." }),
        status);
      const hash = location.hash;
      const poll = async () => {
        if (location.hash !== hash) return stopLoginPoll();
        try {
          const r = await api(`/api/personal-channels/${ch.id}/login/status/`, { method: "POST", body: { login_id: qr.login_id } });
          if (r.state === "confirmed") {
            toast("Đã kết nối Zalo: " + (r.display_name || r.account_id || ""));
            location.hash = "#/channels";
            return;
          }
          if (r.state === "expired" || r.state === "failed") {
            status.textContent = r.state === "expired" ? "Mã QR đã hết hạn. Bấm tạo mã mới." : "Đăng nhập không thành công. Bấm tạo mã mới.";
            startBtn.disabled = false;
            return;
          }
          if (r.state === "scanned") status.textContent = "Đã quét. Hãy bấm Đăng nhập trên điện thoại…";
        } catch (e) { status.textContent = e.message; startBtn.disabled = false; return; }
        loginPoll = setTimeout(poll, 3000);
      };
      loginPoll = setTimeout(poll, 3000);
      startBtn.disabled = false;
    } catch (e) { toast(e.message, "error"); startBtn.disabled = false; }
  };
  startBtn.addEventListener("click", startLogin);
  return h("div", { class: "card stack" },
    h("h2", { text: "Bước 2: Quét mã QR bằng Zalo trên điện thoại" }),
    h("p", { class: "muted small", text: "Không cần nhập số điện thoại hay mật khẩu. Hệ thống nhận ra số Zalo của bạn sau khi quét. Mỗi số Zalo chỉ gắn được với một kênh đang chạy: nếu số này đang chạy ở kênh khác, hãy xóa hoặc đăng xuất kênh đó trước (quét ở đây sẽ làm Zalo ngắt phiên của kênh kia)." }),
    startBtn, box);
}

function connectOA(ch) {
  const btn = h("button", { class: "btn primary block", text: ch.status === "active" ? "Kết nối lại Zalo OA" : "Đăng nhập Zalo để cấp quyền OA" });
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      const r = await api(`/api/channels/${ch.id}/oauth/start/`, { method: "POST" });
      location.href = r.authorize_url;
    } catch (e) { toast(e.message, "error"); btn.disabled = false; }
  });
  return h("div", { class: "card stack" },
    h("h2", { text: "Cấp quyền cho Zalo OA" }),
    h("ol", { class: "small" },
      h("li", { text: "Bấm nút bên dưới, trang Zalo sẽ mở ra." }),
      h("li", { text: "Đăng nhập bằng tài khoản Zalo đang quản trị OA, chọn đúng OA và bấm Cho phép." }),
      h("li", { text: "Zalo đưa bạn quay lại đây và kênh chuyển sang Hoạt động." })),
    btn);
}

function connectBot(ch) {
  const token = h("input", { id: "bot_token", type: "password", autocomplete: "off", placeholder: "Dán token của bot" });
  const delivery = select("bot_delivery", { webhook: "Webhook (khuyên dùng khi có tên miền)", polling: "Hỏi định kỳ (máy không có tên miền công khai)" }, "webhook");
  const btn = h("button", { class: "btn primary block", text: "Kết nối Bot" });
  btn.addEventListener("click", async () => {
    if (!token.value.trim()) { toast("Hãy dán token của bot.", "error"); return; }
    btn.disabled = true;
    try {
      await api(`/api/channels/${ch.id}/bot/connect/`, { method: "POST", body: { bot_token: token.value.trim(), delivery: delivery.value } });
      toast("Đã kết nối Zalo Bot.");
      location.hash = "#/channels";
    } catch (e) { toast(e.message, "error"); btn.disabled = false; }
  });
  return h("div", { class: "card stack" },
    h("h2", { text: "Nhập token Zalo Bot" }),
    h("p", { class: "muted small", text: "Lấy token trong Zalo Bot Platform (bot.zapps.me) ở phần quản lý bot. Token được mã hóa khi lưu." }),
    field("Token", token), field("Cách nhận tin", delivery), btn);
}
