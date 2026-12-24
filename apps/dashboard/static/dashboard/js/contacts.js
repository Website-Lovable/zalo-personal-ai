/* Trợ lý Zalo AI admin UI — Liên hệ: list and contact detail.
 * Classic script (no build step): top-level names are shared with the other UI files,
 * which load in order from app.html; app.js loads last and starts the app. */
"use strict";

// Contacts -------------------------------------------------------------------------
let contactQuery = "";
async function viewContacts(tabParam) {
  current = null;
  const tab = tabParam === "groups" ? "groups" : "people";
  await page("Liên hệ", async () => {
    const tabs = h("div", { class: "tabs", role: "group", "aria-label": "Liên hệ hoặc nhóm" },
      [["people", "Người liên hệ"], ["groups", "Nhóm liên hệ"]].map(([k, t]) => h("button", { type: "button", class: "btn small", "aria-pressed": String(k === tab),
        onclick: () => { location.hash = "#/contacts" + (k === "groups" ? "?tab=groups" : ""); }, text: t })));
    return h("div", { class: "stack" }, tabs, tab === "groups" ? await contactGroupsList() : await contactPeopleList());
  });
}

// "Qua nick: Thầy Sơn · 0983 *** 369" + role chip, when the API says which Zalo account the contact came through.
const contactNickLine = (c) => (c.channel_identity && nickText(c.channel_identity)
  ? h("div", { class: "row small muted nick-line" }, h("span", { class: "ellipsis", text: "Qua nick: " + nickText(c.channel_identity) }), roleChip(c.channel_identity)) : null);

async function contactPeopleList() {
  const row = (c) => h("a", { class: "card list-item", href: "#/contacts/" + c.id },
      h("div", { class: "row" }, h("strong", { class: "grow ellipsis", text: c.display_name }), originChip(c.data_origin)),
      h("div", { class: "row small wrap" },
        c.relationship_type && c.relationship_type !== "unknown" ? chip(label("relationship", c.relationship_type)) : null,
        chip(label("reply_permission", c.reply_permission)),
        // "Chưa rõ" consent is the default, so only a decided state is worth a chip.
        c.consent_status && c.consent_status !== "unknown" ? chip(label("consent", c.consent_status), c.has_consent ? "ok" : "danger") : null),
      contactNickLine(c));
  return searchableList({
    placeholder: "Tìm theo tên, mã Zalo, mã khách…", query: () => contactQuery, setQuery: (q) => { contactQuery = q; },
    url: (q) => "/api/contacts/" + (q ? "?search=" + encodeURIComponent(q) : ""),
    row, emptyText: (q) => (q ? "Không tìm thấy liên hệ." : "Chưa có liên hệ."),
  });
}

async function viewContact(id) {
  current = null;
  await page("Liên hệ", async () => {
    const [c, memory, groups] = await Promise.all([api(`/api/contacts/${id}/`), api(`/api/contacts/${id}/memory/`), api("/api/contact-groups/")]);
    const name = h("input", { id: "display_name", value: c.display_name });
    const rel = select("relationship_type", L.relationship, c.relationship_type);
    const perm = select("reply_permission", L.reply_permission, c.reply_permission);
    const notes = h("textarea", { id: "relationship_notes", value: c.relationship_notes || "" });
    const consent = select("consent_status", L.consent, c.consent_status);
    const source = select("consent_source", L.consent_source, c.consent_source || "");
    const save = h("button", { class: "btn primary block", text: "Lưu thay đổi" });
    save.addEventListener("click", async () => {
      save.disabled = true;
      const body = { display_name: name.value, relationship_type: rel.value, reply_permission: perm.value, relationship_notes: notes.value };
      if (consent.value !== c.consent_status || source.value !== (c.consent_source || "")) { body.consent_status = consent.value; body.consent_source = source.value; }
      try { await api(`/api/contacts/${id}/`, { method: "PATCH", body }); toast("Đã lưu."); viewContact(id); }
      catch (e) { toast(e.message, "error"); save.disabled = false; }
    });
    const readOnly = !can("admin");
    if (readOnly) [name, rel, perm, notes, consent, source].forEach((el) => { el.disabled = true; });
    return h("div", { class: "stack" },
      h("div", { class: "card stack" },
        h("div", { class: "row" }, h("h2", { class: "grow", text: c.display_name }), originChip(c.data_origin)),
        contactNickLine(c),
        h("dl", { class: "kv" },
          h("dt", { text: "Phân khúc" }), h("dd", { text: label("segment", c.segment) }),
          h("dt", { text: "Mã khách bên phần mềm quản lý khách" }), h("dd", { text: c.crs_customer_id || "—" }),
          h("dt", { text: "NV phụ trách" }), h("dd", { text: c.owner_staff_name || c.owner_staff_ref || "—" }),
          h("dt", { text: "Đồng ý lúc" }), h("dd", { text: fmtTime(c.consent_at) + (c.consent_source ? " (" + label("consent_source", c.consent_source) + ")" : "") }),
          h("dt", { text: "Đã nhắn trước" }), h("dd", { text: c.has_messaged_first ? "Có" : "Chưa" }))),
      h("div", { class: "card" },
        field("Tên hiển thị", name), field("Quan hệ", rel), field("Quyền trả lời", perm), field("Ghi chú quan hệ", notes),
        h("h3", { class: "field", text: "Đồng ý liên hệ (consent)" }),
        h("p", { class: "muted small", text: "Chỉ đánh dấu “Đồng ý” khi có bằng chứng; luôn ghi nguồn. Phần mềm quản lý khách là nguồn chính, thay đổi ở đây được báo sang CRS khi bật tích hợp." }),
        field("Trạng thái", consent), field("Nguồn", source),
        readOnly ? h("p", { class: "muted small", text: "Bạn chỉ có quyền xem." }) : h("div", { class: "field" }, save)),
      contactGroupsCard(Number(id), groups.results),
      h("div", { class: "card" }, h("h2", { text: "AI ghi nhớ về liên hệ này" }),
        memory.results.length ? h("div", { class: "list" }, memory.results.map((m) => h("div", { class: "row small" }, h("span", { class: "grow", text: m.content }), chip("mức " + m.importance)))) : empty("Chưa có ghi nhớ.")));
  });
}

// Which contact groups this person is in; admins tick a box to add or remove.
function contactGroupsCard(contactId, groups) {
  const admin = can("admin");
  const body = groups.length
    ? h("div", { class: "list" }, groups.map((g) => {
      const box = h("input", { type: "checkbox", checked: g.contacts.includes(contactId) || null, disabled: !admin || null });
      box.addEventListener("change", async () => {
        const body = box.checked ? { add: [contactId] } : { remove: [contactId] };
        try { await api(`/api/contact-groups/${g.id}/members/`, { method: "POST", body }); toast(box.checked ? "Đã thêm vào nhóm " + g.name : "Đã bỏ khỏi nhóm " + g.name); }
        catch (e) { toast(e.message, "error"); box.checked = !box.checked; }
      });
      return h("label", { class: "row check" }, box, h("span", { class: "grow", text: g.name }), h("span", { class: "small muted", text: label("reply_permission", g.default_permission) }));
    }))
    : empty("Chưa có nhóm liên hệ nào.");
  return h("div", { class: "card stack-tight" },
    h("div", { class: "row spread" }, h("h2", { text: "Nhóm liên hệ" }), h("a", { class: "small", href: "#/contacts?tab=groups", text: "Quản lý nhóm ›" })), body);
}
