/* Trợ lý Zalo AI admin UI — Kho tri thức riêng của khách (23/12/2026).
 * Khách nối kho của chính họ (Google Drive, Notion, blog, RSS) hoặc tải file lên, rồi duyệt
 * tài liệu nào được đem ra làm quà trong nhóm Zalo. Mỗi khách chỉ thấy kho của mình.
 * Classic script (no build step): top-level names are shared with the other UI files. */
"use strict";

const KNOWLEDGE_KIND_HELP = {
  drive: "Dán link thư mục Google Drive đã chia sẻ “Bất kỳ ai có đường liên kết”.",
  notion: "Dán link trang Notion đã bật “Share to web”.",
  rss: "Dán link RSS của blog, thường là địa chỉ blog kèm /feed.",
  web: "Dán link một trang web hoặc bài viết công khai.",
  upload: "Tải file từ máy bạn lên (.html, .pdf, .docx, .xlsx, ảnh…), tối đa 8 MB mỗi file.",
};

function knowledgeSourceRow(src, redraw) {
  const stale = src.last_error
    ? chip("Lỗi: " + src.last_error, "danger")
    : src.last_synced_at
      ? chip("Đọc lần cuối " + fmtTime(src.last_synced_at), "ok")
      : chip("Chưa đọc lần nào");

  const actions = [];
  if (can("team_lead")) {
    if (src.kind === "upload") {
      const upload = h("button", { class: "btn small", text: "Tải file lên" });
      upload.addEventListener("click", () => knowledgeUpload(src, redraw));
      actions.push(upload);
    } else {
      const sync = h("button", { class: "btn small", text: "Đọc lại ngay" });
      sync.addEventListener("click", async () => {
        sync.disabled = true;
        try {
          const r = await api("/api/knowledge/sources/" + src.id + "/sync/", { method: "POST" });
          toast("Đã thêm " + r.added + ", cập nhật " + r.updated + " tài liệu.");
          redraw();
        } catch (e) { toast(e.message, "error"); sync.disabled = false; }
      });
      actions.push(sync);
    }
  }
  if (can("admin")) {
    const del = h("button", { class: "btn small danger", text: "Xóa" });
    del.addEventListener("click", async () => {
      if (!(await askConfirm("Xóa nguồn “" + src.name + "”?\n\nMọi tài liệu đã đọc từ nguồn này cũng bị xóa khỏi kho."))) return;
      try { await api("/api/knowledge/sources/" + src.id + "/", { method: "DELETE" }); toast("Đã xóa nguồn."); redraw(); }
      catch (e) { toast(e.message, "error"); }
    });
    actions.push(del);
  }

  // Tên nguồn đứng riêng một dòng: trên điện thoại, để chung hàng với các nhãn thì tên bị
  // bóp lại còn vài chữ một dòng.
  return h("article", { class: "card stack" },
    h("strong", { text: src.name }),
    src.url ? h("div", { class: "muted small ellipsis", text: src.url }) : null,
    h("div", { class: "row small" },
      chip(src.kind_display),
      src.is_active ? null : chip("Tắt"),
      src.use_as_gifts ? chip("Dùng làm quà", "info") : null,
      stale, chip(src.doc_count + " tài liệu")),
    actions.length ? h("div", { class: "row" }, actions) : null);
}

function knowledgeUpload(src, redraw) {
  const input = h("input", { type: "file", id: "kn-file" });
  const title = h("input", { type: "text", id: "kn-title", placeholder: "Để trống thì lấy tên file" });
  const dept = h("input", { type: "text", id: "kn-dept", placeholder: "Ví dụ: Kinh doanh, Marketing" });
  openDialog((close) => {
    const ok = h("button", { type: "submit", class: "btn primary", text: "Tải lên" });
    const cancel = h("button", { type: "button", class: "btn ghost", text: "Hủy" });
    cancel.addEventListener("click", () => close(null));
    const form = h("form", { class: "stack" },
      h("p", { class: "dialog-title", text: "Tải tài liệu lên kho của bạn" }),
      h("p", { class: "muted small", text: KNOWLEDGE_KIND_HELP.upload }),
      field("Chọn file", input), field("Tên tài liệu", title), field("Dành cho phòng ban", dept),
      h("div", { class: "row dialog-actions" }, cancel, ok));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!input.files || !input.files[0]) { toast("Chưa chọn file.", "error"); return; }
      ok.disabled = true;
      const body = new FormData();
      body.append("file", input.files[0]);
      if (title.value.trim()) body.append("title", title.value.trim());
      if (dept.value.trim()) body.append("department", dept.value.trim());
      try {
        await api("/api/knowledge/sources/" + src.id + "/upload/", { method: "POST", body });
        toast("Đã tải tài liệu lên kho của bạn.");
        close(true);
        redraw();
      } catch (err) { toast(err.message, "error"); ok.disabled = false; }
    });
    return { body: form, focus: input };
  });
}

function knowledgeAddSource(summary, redraw) {
  const url = h("input", { type: "url", id: "kn-url", placeholder: "https://… (Drive, Notion, blog)" });
  const name = h("input", { type: "text", id: "kn-name", placeholder: "Để trống thì lấy theo link" });
  const kinds = Object.fromEntries((summary.kinds || []).map((k) => [k.value, k.label]));
  const kind = select("kn-kind", { "": "Tự nhận ra theo link", ...kinds }, "");
  const dept = h("input", { type: "text", id: "kn-src-dept", placeholder: "Ví dụ: Kinh doanh" });
  const gifts = h("input", { type: "checkbox", id: "kn-gifts" });
  const help = h("p", { class: "muted small", text: "Chỉ nhận địa chỉ công khai: hệ thống đọc, không đăng nhập hộ bạn và không giữ mật khẩu của bạn." });
  const syncHelp = () => { help.textContent = KNOWLEDGE_KIND_HELP[kind.value] || "Chỉ nhận địa chỉ công khai: hệ thống đọc, không đăng nhập hộ bạn và không giữ mật khẩu của bạn."; };
  kind.addEventListener("change", () => { url.disabled = kind.value === "upload"; syncHelp(); });

  openDialog((close) => {
    const ok = h("button", { type: "submit", class: "btn primary", text: "Thêm nguồn" });
    const cancel = h("button", { type: "button", class: "btn ghost", text: "Hủy" });
    cancel.addEventListener("click", () => close(null));
    const form = h("form", { class: "stack" },
      h("p", { class: "dialog-title", text: "Thêm nguồn tri thức của bạn" }), help,
      field("Loại nguồn", kind), field("Link kho", url), field("Tên gọi", name),
      field("Dành cho phòng ban", dept),
      h("label", { class: "check" }, gifts, h("span", { text: "Cho phép lấy tài liệu từ nguồn này làm quà trong nhóm Zalo" })),
      h("div", { class: "row dialog-actions" }, cancel, ok));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      ok.disabled = true;
      const body = { url: url.value.trim(), use_as_gifts: gifts.checked, department: dept.value.trim() };
      if (kind.value) body.kind = kind.value;
      if (name.value.trim()) body.name = name.value.trim();
      try {
        await api("/api/knowledge/sources/", { method: "POST", body });
        toast("Đã thêm nguồn. Bấm “Đọc lại ngay” để lấy tài liệu về.");
        close(true);
        redraw();
      } catch (err) { toast(err.message, "error"); ok.disabled = false; }
    });
    return { body: form, focus: url };
  });
}

function knowledgeDocRow(doc, redraw) {
  const approve = h("input", { type: "checkbox", id: "kn-doc-" + doc.id, checked: doc.approved_as_gift ? true : null, disabled: can("team_lead") ? null : true });
  approve.addEventListener("change", async () => {
    approve.disabled = true;
    try {
      await api("/api/knowledge/docs/" + doc.id + "/", { method: "PATCH", body: { approved_as_gift: approve.checked } });
      toast(approve.checked ? "Đã duyệt tài liệu này làm quà." : "Đã bỏ duyệt tài liệu này.");
      approve.disabled = false;
    } catch (e) { toast(e.message, "error"); approve.checked = !approve.checked; approve.disabled = false; }
  });
  return h("article", { class: "card stack-tight" },
    h("strong", { text: doc.title }),
    doc.summary ? h("p", { class: "muted small", text: doc.summary }) : null,
    h("div", { class: "row small" },
      doc.department ? chip(doc.department) : null,
      doc.has_file ? chip("có file", "ok") : null),
    h("div", { class: "row small" },
      h("label", { class: "check", for: approve.id }, approve, h("span", { text: "Dùng làm quà" })),
      doc.source_name ? h("span", { class: "muted", text: "· " + doc.source_name }) : null,
      doc.url ? h("a", { class: "muted", href: doc.url, target: "_blank", rel: "noopener noreferrer", text: "Mở" }) : null));
}

async function viewKnowledge(tab) {
  current = null;
  const which = tab === "docs" ? "docs" : "sources";
  await page("Kho tri thức", async () => {
    const [summary, sources, docs] = await Promise.all([
      api("/api/knowledge/summary/"),
      api("/api/knowledge/sources/"),
      api("/api/knowledge/docs/"),
    ]);
    const redraw = () => viewKnowledge(which);

    const quota = summary.max_sources === null
      ? summary.sources + " nguồn (gói của bạn không giới hạn)"
      : summary.sources + "/" + summary.max_sources + " nguồn";
    const intro = h("div", { class: "card stack" },
      h("h2", { text: "Kho tri thức của riêng bạn" }),
      h("p", { class: "muted small", text: "Nối kho tài liệu của chính bạn — Google Drive, Notion, blog — hoặc tải file lên. Trợ lý AI đọc kho này để soạn nội dung và trao quà cho khách của bạn. Khách hàng khác không thấy kho của bạn, và bạn không dùng kho của ai khác." }),
      h("div", { class: "row small" }, chip(quota), chip(summary.docs + " tài liệu"), chip(summary.approved_gifts + " tài liệu đã duyệt làm quà", "info")));

    const add = h("button", { class: "btn primary", text: "＋ Thêm nguồn" });
    add.addEventListener("click", () => knowledgeAddSource(summary, redraw));
    const syncAll = h("button", { class: "btn", text: "Đọc lại tất cả" });
    syncAll.addEventListener("click", async () => {
      syncAll.disabled = true;
      try {
        const r = await api("/api/knowledge/sources/sync-all/", { method: "POST" });
        toast("Đã thêm " + r.added + ", cập nhật " + r.updated + " tài liệu" + (r.errors ? ", " + r.errors + " nguồn lỗi." : "."));
        redraw();
      } catch (e) { toast(e.message, "error"); syncAll.disabled = false; }
    });
    const publish = h("button", { class: "btn", text: "Đưa vào kho quà" });
    publish.addEventListener("click", async () => {
      if (!(await askConfirm("Đưa " + summary.approved_gifts + " tài liệu đã duyệt vào kho quà của bạn?\n\nTrợ lý sẽ dùng chính những tài liệu này khi trao quà trong nhóm Zalo.", { okText: "Đưa vào kho quà" }))) return;
      try {
        const r = await api("/api/knowledge/docs/publish-gifts/", { method: "POST" });
        toast("Đã thêm " + r.created + ", cập nhật " + r.updated + " món quà trong kho của bạn.");
      } catch (e) { toast(e.message, "error"); }
    });
    const bar = can("team_lead") ? h("div", { class: "row" }, add, syncAll, summary.approved_gifts ? publish : null) : null;

    const tabs = h("div", { class: "tabs", role: "group", "aria-label": "Nguồn hoặc tài liệu" },
      [["sources", "Nguồn (" + summary.sources + ")"], ["docs", "Tài liệu (" + summary.docs + ")"]].map(([k, t]) =>
        h("button", { type: "button", class: "btn small", "aria-pressed": String(k === which),
          onclick: () => { location.hash = "#/knowledge" + (k === "docs" ? "?tab=docs" : ""); }, text: t })));

    const body = which === "sources"
      ? (sources.results.length
        ? h("div", { class: "list" }, sources.results.map((s) => knowledgeSourceRow(s, redraw)))
        : empty("Chưa có nguồn nào. Bấm “Thêm nguồn” rồi dán link Google Drive, Notion hoặc blog của bạn."))
      : (docs.results.length
        ? h("div", { class: "list" }, docs.results.map((d) => knowledgeDocRow(d, redraw)))
        : empty("Kho chưa có tài liệu. Thêm một nguồn rồi bấm “Đọc lại ngay”, hoặc tải file lên."));

    return h("div", { class: "stack" }, intro, bar, tabs, body);
  });
}
