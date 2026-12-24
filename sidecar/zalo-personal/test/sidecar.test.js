import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { test } from "node:test";

import { classifyClose, classifyError } from "../src/classify.js";
import { makeFence } from "../src/fence.js";
import { createServer, EMIT_DELAYS_MS, makeEmitter } from "../src/server.js";
import { attachmentOf, LoginState, SessionManager } from "../src/sessions.js";
import { sign, signedHeaders, verify } from "../src/signing.js";

const SECRET = "s".repeat(40);
const KEY = "0b6f8f5e-1d1e-4c4a-9a51-7d1c2f0e9a10";

class FakeListener extends EventEmitter {
  start() {
    this.started = true;
  }
  stop() {
    this.started = false;
  }
}

function fakeApi({ ownId = "acc-1", sendImpl } = {}) {
  return {
    listener: new FakeListener(),
    getOwnId: () => ownId,
    sent: [],
    async sendMessage(content, threadId, type) {
      if (sendImpl) return sendImpl(content, threadId, type);
      this.sent.push([content.msg, threadId, type]);
      return { message: { msgId: 42 }, attachment: [] };
    },
  };
}

function fakeZaloFactory(api, { qr = true } = {}) {
  const state = { callback: null, resolveLogin: null };
  const createZalo = () => ({
    loginQR(_options, callback) {
      state.callback = callback;
      return new Promise((resolve, reject) => {
        state.resolveLogin = resolve;
        state.rejectLogin = reject;
        if (qr) {
          callback({ type: 0, data: { image: "QUJD" }, actions: { abort: () => {} } });
        }
      });
    },
    async login(credentials) {
      if (credentials.imei !== "imei-1") throw new Error("Request failed with status code 401");
      return api;
    },
  });
  return { createZalo, state };
}

test("signature round trip and tolerance", () => {
  const body = Buffer.from('{"a":1}');
  const headers = signedHeaders(SECRET, body);
  assert.ok(verify(SECRET, headers, body));
  assert.ok(!verify("other".repeat(10), headers, body));
  assert.ok(!verify(SECRET, headers, Buffer.from('{"a":2}')));
  const old = String(Math.floor(Date.now() / 1000) - 1000);
  assert.ok(
    !verify(SECRET, { "x-zp-timestamp": old, "x-zp-signature": sign(SECRET, old, body) }, body),
  );
});

test("classification of errors and listener close codes", () => {
  assert.equal(classifyError(new Error("Tài khoản bị chặn gửi tin")), "blocked");
  assert.equal(classifyError(new Error("Request failed with status code 401")), "session_expired");
  assert.equal(classifyError(new Error("timeout")), null);
  assert.equal(classifyClose(1000), null);
  assert.equal(classifyClose(3000), "session_conflict");
  assert.equal(classifyClose(3003), "kicked");
  assert.equal(classifyClose(1006), "disconnected");
});

test("QR login: pending -> scanned -> confirmed hands the session over once", async () => {
  const api = fakeApi();
  const { createZalo, state } = fakeZaloFactory(api);
  const manager = new SessionManager({ createZalo, emit: async () => {} });
  const started = await manager.startLogin(KEY);
  assert.match(started.qr_image, /^data:image\/png;base64,QUJD$/);
  assert.equal(manager.loginStatus(KEY, started.login_id).state, LoginState.PENDING);
  state.callback({ type: 2, data: { display_name: "Chủ" }, actions: {} });
  assert.equal(manager.loginStatus(KEY, started.login_id).state, LoginState.SCANNED);
  state.callback({ type: 4, data: { cookie: [], imei: "imei-1", userAgent: "UA" }, actions: null });
  state.resolveLogin(api);
  await new Promise((r) => setImmediate(r));
  const done = manager.loginStatus(KEY, started.login_id);
  assert.equal(done.state, LoginState.CONFIRMED);
  assert.equal(done.account_id, "acc-1");
  assert.deepEqual(JSON.parse(done.session), { cookie: [], imei: "imei-1", userAgent: "UA" });
  assert.equal(manager.loginStatus(KEY, started.login_id), null);
  assert.ok(api.listener.started);
  assert.equal(manager.loginStatus("other-key", started.login_id), null);
});

test("only 1-1 messages are forwarded; groups not on the allowlist are dropped", async () => {
  const api = fakeApi();
  const events = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async (key, event) => events.push([key, event]),
  });
  manager.attach(KEY, api, "acc-1");
  api.listener.emit("message", {
    type: 1,
    threadId: "g1",
    data: { msgId: "1", content: "group text" },
  });
  api.listener.emit("message", {
    type: 0,
    threadId: "u1",
    isSelf: false,
    data: { msgId: "2", uidFrom: "u1", dName: "Khách", content: "Chào anh", ts: "1700000000000" },
  });
  assert.equal(events.length, 1);
  const [key, event] = events[0];
  assert.equal(key, KEY);
  assert.equal(event.message.text, "Chào anh");
  assert.equal(event.message.thread_type, "user");
  assert.equal(event.event_id, `${KEY}:2`);
  assert.equal(event.message.attachment, null);
  assert.equal(event.message.cli_msg_id, "");
});

test("a group on the allowlist is forwarded with mentions, quote and mentions_me", async () => {
  const api = fakeApi({ ownId: "me-1" });
  const events = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async (key, event) => events.push(event),
  });
  manager.attach(KEY, api, "me-1");
  manager.setGroupAllowlist(KEY, ["g1"]);
  api.listener.emit("message", {
    type: 1,
    threadId: "g1",
    isSelf: false,
    data: {
      msgId: "10",
      uidFrom: "u1",
      dName: "Lan",
      content: "@Trợ lý ơi giúp em với",
      ts: "1700000000000",
      mentions: [{ uid: "me-1", pos: 0, len: 8 }],
      quote: { ownerId: "me-1", cliMsgId: 5, globalMsgId: 5, msg: "Mẹo tuần này" },
    },
  });
  assert.equal(events.length, 1);
  const [event] = events;
  assert.equal(event.message.thread_type, "group");
  assert.equal(event.message.mentions_me, true);
  assert.equal(event.message.replies_to_me, true);
  assert.equal(event.message.quote.text, "Mẹo tuần này");

  // A group not on the list stays silent, even after a different one was allowed.
  api.listener.emit("message", { type: 1, threadId: "g2", data: { msgId: "11", content: "x" } });
  assert.equal(events.length, 1);
});

test("a group dropped for not being on the allowlist is logged (id only, no content)", async () => {
  const api = fakeApi({ ownId: "me-1" });
  const logs = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async () => {},
    log: (...args) => logs.push(args),
  });
  manager.attach(KEY, api, "me-1");
  manager.setGroupAllowlist(KEY, ["g1"]);
  api.listener.emit("message", {
    type: 1,
    threadId: "g2",
    data: { msgId: "20", content: "nội dung bí mật của nhóm" },
  });
  assert.equal(logs.length, 1);
  assert.deepEqual(logs[0], ["group message dropped: not on allowlist", KEY, "g2"]);
  assert.ok(!logs.some((args) => args.some((a) => String(a).includes("bí mật"))));
});

test("an @all mention counts as mentioning the assistant too (uid \"-1\" sentinel)", async () => {
  const api = fakeApi({ ownId: "me-1" });
  const events = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async (key, event) => events.push(event),
  });
  manager.attach(KEY, api, "me-1");
  manager.setGroupAllowlist(KEY, ["g1"]);
  api.listener.emit("message", {
    type: 1,
    threadId: "g1",
    isSelf: false,
    data: {
      msgId: "12",
      uidFrom: "u1",
      dName: "Lan",
      content: "@All ai giúp em với",
      ts: "1700000000000",
      mentions: [{ uid: "-1", pos: 0, len: 4 }],
    },
  });
  assert.equal(events.length, 1);
  assert.equal(events[0].message.mentions_me, true);
});

test("the assistant being removed from a group becomes a group_event; another member leaving does not", async () => {
  const api = fakeApi({ ownId: "me-1" });
  const events = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async (key, event) => events.push(event),
  });
  manager.attach(KEY, api, "me-1");
  manager.setGroupAllowlist(KEY, ["g1"]);
  api.listener.emit("group_event", {
    type: "remove_member",
    threadId: "g1",
    data: { updateMembers: [{ id: "u2" }] },
  });
  assert.equal(events.length, 0); // someone else was removed
  api.listener.emit("group_event", {
    type: "remove_member",
    threadId: "g1",
    data: { updateMembers: [{ id: "me-1" }] },
  });
  assert.equal(events.length, 1);
  assert.equal(events[0].type, "group_event");
  assert.equal(events[0].event, "removed_from_group");
});

test("groupSend puts the mention at the start and targets ThreadType.Group", async () => {
  const api = fakeApi();
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, api, "acc-1");
  const result = await manager.sendGroup(KEY, "g1", "chị xem lại ngân sách nhé", {
    mentionUid: "u1",
    mentionName: "Lan",
  });
  assert.equal(result.status, 200);
  assert.equal(result.body.ok, true);
  const [text, threadId, type] = api.sent[0];
  assert.equal(threadId, "g1");
  assert.equal(type, 1);
  assert.equal(text.startsWith("@Lan "), true);
});

test("groupSend quote carries what zca-js needs (string content, msgType, sender, ts)", async () => {
  const bodies = [];
  const api = fakeApi({
    sendImpl: async (body) => {
      bodies.push(body);
      return { message: { msgId: 7 }, attachment: [] };
    },
  });
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, api, "acc-1");
  const result = await manager.sendGroup(KEY, "g1", "dạ em chào", {
    mentionUid: "u1",
    mentionName: "Lan",
    quote: { msg_id: "55", from_id: "u1", text: "anh sơn ơi", ts: 1700000000000 },
  });
  assert.equal(result.body.ok, true);
  assert.deepEqual(bodies[0].quote, {
    content: "anh sơn ơi",
    msgType: "webchat",
    propertyExt: undefined,
    uidFrom: "u1",
    msgId: "55",
    cliMsgId: "55",
    ts: 1700000000000,
    ttl: 0,
  });
});

test("groupSend retries without the quote when Zalo rejects it, so the reply still arrives", async () => {
  const bodies = [];
  const api = fakeApi({
    sendImpl: async (body) => {
      bodies.push(body);
      if (body.quote) throw new TypeError("Cannot read properties of undefined (reading 'thumb')");
      return { message: { msgId: 8 }, attachment: [] };
    },
  });
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, api, "acc-1");
  const result = await manager.sendGroup(KEY, "g1", "dạ em chào", {
    quote: { msg_id: "55", from_id: "u1", text: "hi", ts: 1 },
  });
  assert.equal(result.body.ok, true);
  assert.equal(bodies.length, 2);
  assert.equal(bodies[1].quote, undefined);
});

test("groupSend reports a failure that is not about the quote", async () => {
  const api = fakeApi({
    sendImpl: async () => {
      throw new Error("boom");
    },
  });
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, api, "acc-1");
  const result = await manager.sendGroup(KEY, "g1", "x");
  assert.equal(result.body.ok, false);
  assert.equal(result.body.error, "boom");
});

test("photos and videos carry their type and links, never other fields", async () => {
  const api = fakeApi();
  const events = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async (key, event) => events.push(event),
  });
  manager.attach(KEY, api, "acc-1");
  api.listener.emit("message", {
    type: 0,
    threadId: "u1",
    data: {
      msgId: "3",
      uidFrom: "u1",
      msgType: "chat.photo",
      content: { href: "https://f1.photo.talk.zdn.vn/a.jpg", thumb: "javascript:x", title: "nhìn nè", params: "{}" },
    },
  });
  const msg = events[0].message;
  assert.equal(msg.text, null);
  assert.equal(msg.msg_type, "chat.photo");
  assert.deepEqual(msg.attachment, {
    href: "https://f1.photo.talk.zdn.vn/a.jpg",
    thumb: "",
    title: "nhìn nè",
    description: "",
  });
  assert.equal(attachmentOf("text"), null);
  assert.equal(attachmentOf({ params: "{}" }), null);
});

test("listGroups fetches ids then info, and shapes the result", async () => {
  const api = fakeApi();
  api.getAllGroups = async () => ({ gridVerMap: { g1: "1", g2: "1" } });
  api.getGroupInfo = async (ids) => {
    assert.deepEqual(ids, ["g1", "g2"]);
    return {
      gridInfoMap: {
        g1: { groupId: "g1", name: "Lớp AI K1", totalMember: 12 },
        g2: { groupId: "g2", name: "Lớp AI K2", totalMember: 8 },
      },
    };
  };
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, api, "acc-1");
  const result = await manager.listGroups(KEY);
  assert.equal(result.status, 200);
  assert.deepEqual(result.body.groups, [
    { group_id: "g1", name: "Lớp AI K1", member_count: 12 },
    { group_id: "g2", name: "Lớp AI K2", member_count: 8 },
  ]);
});

test("listGroups with no groups, no session, and a failing call", async () => {
  const api = fakeApi();
  api.getAllGroups = async () => ({ gridVerMap: {} });
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, api, "acc-1");
  assert.deepEqual((await manager.listGroups(KEY)).body, { ok: true, groups: [] });
  assert.equal((await manager.listGroups("other-key")).status, 409);

  api.getAllGroups = async () => {
    throw new Error("boom");
  };
  const result = await manager.listGroups(KEY);
  assert.equal(result.status, 200);
  assert.equal(result.body.ok, false);
});

test("listGroups asks Zalo in batches so a big account is not refused", async () => {
  // Field report 23/12/2026: an owner with 120 groups got "Tham số không hợp lệ" and an
  // empty list, because every id went into one getGroupInfo call.
  const api = fakeApi();
  const ids = Array.from({ length: 120 }, (_, i) => "g" + i);
  api.getAllGroups = async () => ({ gridVerMap: Object.fromEntries(ids.map((id) => [id, "1"])) });
  const batches = [];
  api.getGroupInfo = async (batch) => {
    batches.push(batch.length);
    if (batch.length > 50) throw new Error("Tham số không hợp lệ");
    return {
      gridInfoMap: Object.fromEntries(
        batch.map((id) => [id, { groupId: id, name: "Nhóm " + id, totalMember: 3 }]),
      ),
    };
  };
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, api, "acc-1");
  const result = await manager.listGroups(KEY);
  assert.deepEqual(batches, [50, 50, 20]);
  assert.equal(result.body.ok, true);
  assert.equal(result.body.groups.length, 120);
  assert.equal(result.body.missing, undefined);
});

test("listGroups keeps the batches that worked and reports a total failure", async () => {
  const api = fakeApi();
  const ids = Array.from({ length: 60 }, (_, i) => "g" + i);
  api.getAllGroups = async () => ({ gridVerMap: Object.fromEntries(ids.map((id) => [id, "1"])) });
  let call = 0;
  api.getGroupInfo = async (batch) => {
    call += 1;
    if (call === 1) throw new Error("Tham số không hợp lệ");
    return {
      gridInfoMap: Object.fromEntries(
        batch.map((id) => [id, { groupId: id, name: "Nhóm " + id, totalMember: 3 }]),
      ),
    };
  };
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, api, "acc-1");
  const partial = await manager.listGroups(KEY);
  assert.equal(partial.body.ok, true);
  assert.equal(partial.body.groups.length, 10);
  assert.equal(partial.body.missing, 50);

  api.getGroupInfo = async () => {
    throw new Error("Tham số không hợp lệ");
  };
  const failed = await manager.listGroups(KEY);
  assert.equal(failed.body.ok, false);
  assert.equal(failed.body.error, "Tham số không hợp lệ");
});

test("listener kicked -> restriction event and session dropped", async () => {
  const api = fakeApi();
  const events = [];
  const manager = new SessionManager({ createZalo: () => ({}), emit: async (k, e) => events.push(e) });
  manager.attach(KEY, api, "acc-1");
  api.listener.emit("closed", 3003, "kick");
  assert.equal(events[0].type, "restriction");
  assert.equal(events[0].restriction.kind, "kicked");
  assert.equal(manager.sessions.size, 0);
});

test("send: no session -> 409, ok -> message id, blocked -> restriction", async () => {
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  assert.equal((await manager.send(KEY, "u1", "hi")).status, 409);
  const api = fakeApi();
  manager.attach(KEY, api, "acc-1");
  const ok = await manager.send(KEY, "u1", "hi");
  assert.deepEqual(ok.body, { ok: true, message_id: "42" });
  assert.deepEqual(api.sent[0], ["hi", "u1", 0]);
  const blockedApi = fakeApi({
    sendImpl: async () => {
      throw new Error("Bạn đã bị chặn gửi tin nhắn");
    },
  });
  manager.attach(KEY, blockedApi, "acc-1");
  const blocked = await manager.send(KEY, "u1", "hi");
  assert.equal(blocked.body.restriction, "blocked");
  assert.equal(manager.sessions.size, 0);
});

test("restore: valid session attaches, bad one is a restriction", async () => {
  const api = fakeApi();
  const { createZalo } = fakeZaloFactory(api);
  const manager = new SessionManager({ createZalo, emit: async () => {} });
  const good = await manager.restore(KEY, JSON.stringify({ cookie: [], imei: "imei-1", userAgent: "UA" }));
  assert.deepEqual(good, { ok: true, account_id: "acc-1" });
  manager.stop(KEY);
  const bad = await manager.restore(KEY, JSON.stringify({ cookie: [], imei: "x", userAgent: "UA" }));
  assert.equal(bad.ok, false);
  assert.equal(bad.restriction, "session_expired");
  assert.equal((await manager.restore(KEY, "not json")).restriction, "session_expired");
});

test("restore keeps a live session instead of opening a second connection", async () => {
  const api = fakeApi();
  let logins = 0;
  const createZalo = () => ({
    async login() {
      logins += 1;
      return api;
    },
  });
  // No in-place reopen here: this test is about Django restoring after a drop.
  const manager = new SessionManager({ createZalo, emit: async () => {}, restartDelaysMs: [] });
  const session = JSON.stringify({ cookie: [], imei: "imei-1", userAgent: "UA" });
  assert.deepEqual(manager.state(KEY), { live: false });
  assert.equal((await manager.restore(KEY, session)).ok, true);
  const again = await manager.restore(KEY, session);
  assert.deepEqual(again, { ok: true, account_id: "acc-1", already: true });
  assert.equal(logins, 1);
  assert.equal(api.listener.started, true);
  assert.deepEqual(manager.state(KEY), { live: true, account_id: "acc-1", connected: true, last_alive_at: null, restarts: 0 });
  api.listener.emit("closed", 1006);
  assert.deepEqual(manager.state(KEY), { live: false });
});

test("typing indicator is cosmetic: errors never stop the session", async () => {
  const api = fakeApi();
  const typed = [];
  api.sendTypingEvent = async (threadId, type) => {
    typed.push([threadId, type]);
    if (threadId === "boom") throw new Error("Tài khoản bị chặn");
  };
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  assert.equal((await manager.typing(KEY, "u1")).status, 409);
  manager.attach(KEY, api, "acc-1");
  assert.deepEqual(await manager.typing(KEY, "u1"), { status: 200, body: { ok: true } });
  const failed = await manager.typing(KEY, "boom");
  assert.equal(failed.body.ok, false);
  assert.equal(failed.body.restriction, undefined);
  assert.equal(manager.sessions.size, 1);
  assert.deepEqual(typed[0], ["u1", 0]);
});

test("reactions and stickers: cosmetic reactions, keyword stickers", async () => {
  const api = fakeApi();
  const reacted = [];
  api.addReaction = async (icon, dest) => {
    if (dest.threadId === "boom") throw new Error("Tài khoản bị chặn");
    reacted.push([icon, dest]);
    return { msgIds: [1] };
  };
  api.searchSticker = async (keyword) =>
    keyword === "none" ? [] : [{ sticker_id: 7, cate_id: 3, type: 7 }];
  const stickers = [];
  api.sendSticker = async (sticker, threadId, type) => {
    if (threadId === "blocked") throw new Error("spam");
    stickers.push([sticker, threadId, type]);
    return { msgId: 99 };
  };
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  assert.equal((await manager.react(KEY, "u1", "1", "2", "/-heart")).status, 409);
  assert.equal((await manager.sticker(KEY, "u1", "haha")).status, 409);
  manager.attach(KEY, api, "acc-1");
  assert.deepEqual(await manager.react(KEY, "u1", "10", "20", "/-heart"), {
    status: 200,
    body: { ok: true },
  });
  assert.deepEqual(reacted[0], [
    "/-heart",
    { data: { msgId: "10", cliMsgId: "20" }, threadId: "u1", type: 0 },
  ]);
  const failed = await manager.react(KEY, "boom", "1", "2", "/-heart");
  assert.equal(failed.body.ok, false);
  assert.equal(manager.sessions.size, 1); // a reaction never stops the session
  assert.deepEqual(await manager.sticker(KEY, "u1", "haha"), {
    status: 200,
    body: { ok: true, message_id: "99" },
  });
  assert.deepEqual(stickers[0], [{ id: 7, cateId: 3, type: 7 }, "u1", 0]);
  assert.equal((await manager.sticker(KEY, "u1", "none")).body.error, "no_sticker");
  const blocked = await manager.sticker(KEY, "blocked", "haha");
  assert.equal(blocked.body.restriction, "blocked");
  assert.equal(manager.sessions.size, 0);
});

test("sendFile: mp3 bytes go as one attachment; blocked account is a restriction", async () => {
  const api = fakeApi();
  const sent = [];
  api.sendMessage = async (message, threadId, type) => {
    if (threadId === "blocked") throw new Error("spam");
    sent.push([message, threadId, type]);
    return { message: null, attachment: [{ msgId: 77 }] };
  };
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  const data = Buffer.from("ID3-song");
  assert.equal((await manager.sendFile(KEY, "u1", data, "bai-hat.mp3")).status, 409);
  manager.attach(KEY, api, "acc-1");
  assert.deepEqual(await manager.sendFile(KEY, "u1", data, "bai-hat.mp3"), {
    status: 200,
    body: { ok: true, message_id: "77" },
  });
  const [message, threadId, type] = sent[0];
  assert.equal(threadId, "u1");
  assert.equal(type, 0);
  assert.equal(message.attachments[0].filename, "bai-hat.mp3");
  assert.equal(message.attachments[0].metadata.totalSize, data.length);
  const blocked = await manager.sendFile(KEY, "blocked", data, "bai-hat.mp3");
  assert.equal(blocked.body.restriction, "blocked");
  assert.equal(manager.sessions.size, 0);
});

test("HTTP server rejects unsigned requests and serves signed ones", async () => {
  const api = fakeApi();
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, api, "acc-1");
  const server = createServer({ manager, secret: SECRET });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    const health = await fetch(`${base}/healthz`);
    assert.equal(health.status, 200);
    const body = JSON.stringify({ thread_id: "u1", text: "Dạ em chào anh" });
    const unsigned = await fetch(`${base}/v1/sessions/${KEY}/send`, { method: "POST", body });
    assert.equal(unsigned.status, 401);
    const signed = await fetch(`${base}/v1/sessions/${KEY}/send`, {
      method: "POST",
      body,
      headers: signedHeaders(SECRET, Buffer.from(body)),
    });
    assert.equal(signed.status, 200);
    assert.equal((await signed.json()).ok, true);
    const stateBody = Buffer.from("{}");
    const state = await fetch(`${base}/v1/sessions/${KEY}/state`, {
      method: "POST",
      body: stateBody,
      headers: signedHeaders(SECRET, stateBody),
    });
    const stateJson = await state.json();
    assert.equal(stateJson.live, true);
    assert.equal(stateJson.account_id, "acc-1");
    api.sendTypingEvent = async () => {};
    const typingBody = Buffer.from(JSON.stringify({ thread_id: "u1" }));
    const typing = await fetch(`${base}/v1/sessions/${KEY}/typing`, {
      method: "POST",
      body: typingBody,
      headers: signedHeaders(SECRET, typingBody),
    });
    assert.equal((await typing.json()).ok, true);
    const noThread = Buffer.from("{}");
    const bad = await fetch(`${base}/v1/sessions/${KEY}/typing`, {
      method: "POST",
      body: noThread,
      headers: signedHeaders(SECRET, noThread),
    });
    assert.equal(bad.status, 400);
    api.addReaction = async () => ({ msgIds: [1] });
    api.searchSticker = async () => [{ sticker_id: 1, cate_id: 1, type: 7 }];
    api.sendSticker = async () => ({ msgId: 5 });
    api.sendMessage = async () => ({ attachment: [{ msgId: 6 }] });
    for (const [path, payload, status] of [
      ["react", { thread_id: "u1", msg_id: "1", cli_msg_id: "2", icon: "/-heart" }, 200],
      ["react", { thread_id: "u1", msg_id: "1", icon: "/-heart" }, 400],
      ["sticker", { thread_id: "u1", keyword: "haha" }, 200],
      ["sticker", { thread_id: "u1", keyword: " " }, 400],
      ["file", { thread_id: "u1", filename: "mung-sinh-nhat.mp3", data: "SUQz" }, 200],
      ["file", { thread_id: "u1", filename: "../x.sh", data: "SUQz" }, 400],
      ["file", { thread_id: "u1", filename: "a.mp3", data: "" }, 400],
    ]) {
      const raw = Buffer.from(JSON.stringify(payload));
      const response = await fetch(`${base}/v1/sessions/${KEY}/${path}`, {
        method: "POST",
        body: raw,
        headers: signedHeaders(SECRET, raw),
      });
      assert.equal(response.status, status, path);
    }
    const missing = await fetch(`${base}/v1/nope`, { method: "POST" });
    assert.equal(missing.status, 404);
  } finally {
    server.close();
  }
});

test("emitter signs events for Django", async () => {
  const calls = [];
  const emit = makeEmitter({
    djangoUrl: "http://web:8000/",
    secret: SECRET,
    fetchImpl: async (url, init) => {
      calls.push([url, init]);
      return { ok: true, status: 200 };
    },
  });
  await emit(KEY, { type: "message" });
  assert.equal(calls[0][0], `http://web:8000/webhooks/zalo-personal/${KEY}/`);
  assert.ok(verify(SECRET, calls[0][1].headers, Buffer.from(calls[0][1].body)));
});

test("emitter keeps retrying through a web restart (deploy) instead of dropping the message", async () => {
  // Field report 02/12/2026: two inbound messages were lost during a ~10 s web restart.
  const total = EMIT_DELAYS_MS.reduce((a, b) => a + b, 0);
  assert.ok(total >= 60_000, `retry window ${total} ms is shorter than a deploy`);
  let calls = 0;
  const slept = [];
  const emit = makeEmitter({
    djangoUrl: "http://web:8000",
    secret: SECRET,
    sleep: async (ms) => slept.push(ms),
    fetchImpl: async () => {
      calls += 1;
      if (calls < 5) throw new Error("ECONNREFUSED"); // web is down for 4 tries
      return { ok: true, status: 200 };
    },
  });
  assert.equal(await emit(KEY, { type: "message" }), true);
  assert.equal(calls, 5);
  assert.deepEqual(slept, EMIT_DELAYS_MS.slice(0, 4));
});

test("emitter gives up after the schedule and does not retry 4xx", async () => {
  let calls = 0;
  const logs = [];
  const down = makeEmitter({
    djangoUrl: "http://web:8000",
    secret: SECRET,
    delays: [1, 1],
    sleep: async () => {},
    log: (...a) => logs.push(a),
    fetchImpl: async () => {
      calls += 1;
      return { ok: false, status: 502 };
    },
  });
  assert.equal(await down(KEY, { type: "message" }), false);
  assert.equal(calls, 3);
  assert.equal(logs.length, 1);
  calls = 0;
  const rejected = makeEmitter({
    djangoUrl: "http://web:8000",
    secret: SECRET,
    sleep: async () => {},
    fetchImpl: async () => {
      calls += 1;
      return { ok: false, status: 404 };
    },
  });
  await rejected(KEY, { type: "message" });
  assert.equal(calls, 1);
});

test("fence: standby closes sessions, leader re-opens, unreachable Django means standby", async () => {
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  const api = fakeApi();
  manager.attach(KEY, api, "acc-1");
  let answer = { leader: true };
  const fetchImpl = async () => {
    if (answer instanceof Error) throw answer;
    return { ok: true, json: async () => answer };
  };
  const fence = makeFence({ statusUrl: "http://web/cluster/status/", manager, fetchImpl });
  assert.equal(fence.isActive(), false); // starts on standby until Django says otherwise
  assert.equal(await fence.check(), true);
  assert.equal(manager.sessions.size, 1);
  answer = { leader: false };
  assert.equal(await fence.check(), false);
  assert.equal(manager.sessions.size, 0);
  assert.equal(api.listener.started, false);
  answer = { leader: true };
  assert.equal(await fence.check(), true);
  manager.attach(KEY, fakeApi(), "acc-1");
  answer = new Error("down");
  assert.equal(await fence.check(), true); // one blip is tolerated
  assert.equal(await fence.check(), true);
  assert.equal(await fence.check(), false); // third failure in a row: standby
  assert.equal(manager.sessions.size, 0);
});

test("HTTP server refuses session work with 409 standby while fenced", async () => {
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, fakeApi(), "acc-1");
  let active = false;
  const fence = { isActive: () => active };
  const server = createServer({ manager, secret: SECRET, fence });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${server.address().port}`;
  const post = (path, payload) => {
    const body = Buffer.from(JSON.stringify(payload));
    return fetch(`${base}${path}`, { method: "POST", body, headers: signedHeaders(SECRET, body) });
  };
  try {
    assert.equal((await (await fetch(`${base}/healthz`)).json()).active, false);
    const send = await post(`/v1/sessions/${KEY}/send`, { thread_id: "u1", text: "hi" });
    assert.equal(send.status, 409);
    assert.deepEqual(await send.json(), { error: "standby" });
    const restore = await post(`/v1/sessions/${KEY}/restore`, { session: "x" });
    assert.equal(restore.status, 409);
    const state = await post(`/v1/sessions/${KEY}/state`, {});
    assert.equal(state.status, 200); // read-only calls still answer
    active = true;
    const ok = await post(`/v1/sessions/${KEY}/send`, { thread_id: "u1", text: "hi" });
    assert.equal(ok.status, 200);
  } finally {
    server.close();
  }
});

test("designed image: sent as a Buffer attachment with size metadata, large body allowed", async () => {
  const sentImages = [];
  const api = fakeApi({
    sendImpl: async (content, threadId, type) => {
      if (threadId === "blocked") throw new Error("Tài khoản bị chặn");
      sentImages.push([content, threadId, type]);
      return { message: null, attachment: [{ msgId: 77 }] };
    },
  });
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  const jpeg = Buffer.alloc(200 * 1024, 7); // bigger than the 64 KB text limit
  assert.equal((await manager.sendImage(KEY, "u1", jpeg, 1080, 1350)).status, 409);
  manager.attach(KEY, api, "acc-1");
  const server = createServer({ manager, secret: SECRET });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    const body = Buffer.from(
      JSON.stringify({ thread_id: "u1", image: jpeg.toString("base64"), width: 1080, height: 1350 }),
    );
    const response = await fetch(`${base}/v1/sessions/${KEY}/image`, {
      method: "POST",
      body,
      headers: signedHeaders(SECRET, body),
    });
    assert.deepEqual(await response.json(), { ok: true, message_id: "77" });
    const [content, threadId, type] = sentImages[0];
    assert.equal(threadId, "u1");
    assert.equal(type, 0);
    const [attachment] = content.attachments;
    assert.ok(attachment.filename.endsWith(".jpg"));
    assert.equal(attachment.data.length, jpeg.length);
    assert.deepEqual(
      { ...attachment.metadata },
      { totalSize: jpeg.length, width: 1080, height: 1350 },
    );
    const missing = Buffer.from(JSON.stringify({ thread_id: "u1" }));
    const bad = await fetch(`${base}/v1/sessions/${KEY}/image`, {
      method: "POST",
      body: missing,
      headers: signedHeaders(SECRET, missing),
    });
    assert.equal(bad.status, 400);
    const tooBig = Buffer.alloc(70 * 1024, 32);
    // Other routes keep the small limit: the sidecar answers 413 or drops the connection.
    const textStatus = await fetch(`${base}/v1/sessions/${KEY}/send`, {
      method: "POST",
      body: tooBig,
      headers: signedHeaders(SECRET, tooBig),
    }).then(
      (r) => r.status,
      () => 413,
    );
    assert.equal(textStatus, 413);
  } finally {
    server.close();
  }
  const blocked = await manager.sendImage(KEY, "blocked", jpeg, 10, 10);
  assert.equal(blocked.body.ok, false);
  assert.equal(blocked.body.restriction, "blocked");
  assert.equal(manager.sessions.size, 0);
});

test("presence beat pings online status + keepalive, never stops the session", async () => {
  const api = fakeApi();
  const calls = [];
  api.updateActiveStatus = async (active) => calls.push(["active", active]);
  api.keepAlive = async () => calls.push(["keepalive"]);
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, api, "acc-1");
  const result = await manager.presenceTick(KEY);
  assert.deepEqual(result, { ok: true, online: true, keepalive: true });
  assert.deepEqual(calls, [["active", true], ["keepalive"]]);

  api.keepAlive = async () => {
    throw new Error("Request failed with status code 401");
  };
  const failed = await manager.presenceTick(KEY);
  assert.equal(failed.ok, false);
  assert.equal(manager.state(KEY).live, true); // a failed beat does not drop the session
  assert.deepEqual(await manager.presenceTick("other"), { ok: false, error: "no_session" });
});

test("refreshed login is sent to Django once per change", async () => {
  const api = fakeApi();
  let cookies = [{ key: "zpw_sek", value: "a", domain: "chat.zalo.me" }];
  api.getContext = () => ({
    imei: "imei-1",
    userAgent: "UA",
    cookie: { toJSON: () => ({ cookies }) },
  });
  const events = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async (key, event) => events.push([key, event]),
  });
  manager.attach(KEY, api, "acc-1");
  assert.equal(await manager.saveSession(KEY), true);
  assert.equal(await manager.saveSession(KEY), false); // unchanged: nothing sent
  cookies = [{ key: "zpw_sek", value: "b", domain: "chat.zalo.me" }];
  assert.equal(await manager.saveSession(KEY), true);
  assert.equal(events.length, 2);
  const [key, event] = events[1];
  assert.equal(key, KEY);
  assert.equal(event.type, "session_updated");
  assert.equal(event.account_id, "acc-1");
  assert.deepEqual(JSON.parse(event.session), { cookie: cookies, imei: "imei-1", userAgent: "UA" });
});

test("presence timers start on attach and stop with the session", async () => {
  const api = fakeApi();
  let beats = 0;
  api.updateActiveStatus = async () => {
    beats += 1;
  };
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async () => {},
    presenceMs: 20,
  });
  manager.attach(KEY, api, "acc-1");
  await new Promise((r) => setTimeout(r, 70));
  assert.ok(beats >= 2, `expected beats, got ${beats}`);
  manager.stop(KEY);
  const after = beats;
  await new Promise((r) => setTimeout(r, 60));
  assert.equal(beats, after);
});

// --- 15/12/2026: AI went silent until the owner opened Zalo on the phone -------------------
// The Zalo socket died without a close event, or closed abnormally, and messages sent in the
// meantime were never seen. Probe + in-place reopen + catch-up.

class ProbeListener extends EventEmitter {
  constructor({ answers = true } = {}) {
    super();
    this.answers = answers;
    this.starts = 0;
    this.requests = 0;
    this.history = [];
    this.ws = null;
  }
  start() {
    if (this.ws) throw new Error("Already started");
    this.starts += 1;
    const ws = { readyState: 1, terminated: false };
    ws.terminate = () => {
      ws.terminated = true;
      this.ws = null;
      setImmediate(() => this.emit("closed", 1006));
    };
    this.ws = ws;
  }
  stop() {
    this.ws = null;
  }
  requestOldMessages(type) {
    this.requests += 1;
    if (this.answers) setImmediate(() => this.emit("old_messages", this.history, type));
  }
}

function userMsg(id, ts, { isSelf = false } = {}) {
  return {
    type: 0,
    threadId: "u1",
    isSelf,
    data: { msgId: id, uidFrom: isSelf ? "acc-1" : "u1", dName: "Khách", content: "Alo", ts: String(ts) },
  };
}

const tick = () => new Promise((r) => setImmediate(r));

test("catch-up: messages sent while the socket was down are forwarded, old ones are not", async () => {
  const listener = new ProbeListener();
  const api = { listener, getOwnId: () => "acc-1" };
  const events = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async (_key, event) => events.push(event),
    catchupMs: 60 * 60_000,
  });
  const now = Date.now();
  manager.attach(KEY, api, "acc-1", { catchupFrom: now - 60 * 60_000 });
  listener.history = [
    userMsg("new2", now - 60_000),
    userMsg("old", now - 2 * 60 * 60_000),
    userMsg("new1", now - 5 * 60_000),
    { type: 1, threadId: "g1", data: { msgId: "g", ts: String(now) } },
  ];
  assert.equal(await manager.probe(KEY), "answered");
  await tick();
  assert.deepEqual(
    events.map((e) => e.message.msg_id),
    ["new1", "new2"],
  );
  assert.ok(events.every((e) => e.message.catchup === true));
  assert.equal(events[0].message.thread_type, "user");
  manager.stop(KEY);
});

// 23/12/2026: a quiet channel used to print "catch-up 1 message(s)" every probe beat for the
// whole three-hour window, which read like a message stuck in a processing loop. The messages
// are still forwarded every beat (Django de-duplicates), only the log line stops repeating.
test("catch-up logs a message once, but keeps forwarding it on later beats", async () => {
  const listener = new ProbeListener();
  const api = { listener, getOwnId: () => "acc-1" };
  const events = [];
  const logs = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async (_key, event) => events.push(event),
    log: (...args) => logs.push(args.join(" ")),
    catchupMs: 60 * 60_000,
  });
  const now = Date.now();
  manager.attach(KEY, api, "acc-1", { catchupFrom: now - 60 * 60_000 });
  listener.history = [userMsg("m1", now - 60_000)];
  assert.equal(await manager.probe(KEY), "answered");
  await tick();
  assert.equal(await manager.probe(KEY), "answered");
  await tick();
  assert.equal(logs.filter((line) => line.startsWith("catch-up")).length, 1);
  assert.deepEqual(
    events.map((e) => e.message.msg_id),
    ["m1", "m1"],
  );
  // A genuinely new message in the same window is announced.
  listener.history = [userMsg("m1", now - 60_000), userMsg("m2", now - 30_000)];
  assert.equal(await manager.probe(KEY), "answered");
  await tick();
  const lines = logs.filter((line) => line.startsWith("catch-up"));
  assert.equal(lines.length, 2);
  assert.ok(lines[1].includes("1 message(s)"));
  manager.stop(KEY);
});

test("catch-up after a fresh QR login never reaches back before the login", async () => {
  const listener = new ProbeListener();
  const api = { listener, getOwnId: () => "acc-1" };
  const events = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async (_key, event) => events.push(event),
    catchupMs: 60 * 60_000,
  });
  manager.attach(KEY, api, "acc-1"); // default catchupFrom = now
  listener.history = [userMsg("before-login", Date.now() - 60_000)];
  assert.equal(await manager.probe(KEY), "answered");
  assert.equal(events.length, 0);
  manager.stop(KEY);
});

test("a socket that stops answering is reopened in place, without a new login", async () => {
  const listener = new ProbeListener();
  const api = { listener, getOwnId: () => "acc-1" };
  const events = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async (_key, event) => events.push(event),
    probeTimeoutMs: 10,
    restartDelaysMs: [0, 0, 0],
  });
  manager.attach(KEY, api, "acc-1");
  assert.equal(await manager.probe(KEY), "answered");
  listener.answers = false; // half-open: no close event, nothing comes back
  assert.equal(await manager.probe(KEY), "silent");
  assert.equal(await manager.probe(KEY), "reopened");
  await tick();
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(listener.starts, 2);
  assert.equal(manager.state(KEY).live, true);
  assert.equal(events.length, 0); // no restriction: Django never had to step in
  manager.stop(KEY);
});

test("a socket that never answered a probe is left alone", async () => {
  const listener = new ProbeListener({ answers: false });
  const api = { listener, getOwnId: () => "acc-1" };
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async () => {},
    probeTimeoutMs: 5,
  });
  manager.attach(KEY, api, "acc-1");
  for (let i = 0; i < 4; i += 1) assert.equal(await manager.probe(KEY), "silent");
  assert.equal(listener.starts, 1);
  manager.stop(KEY);
});

test("abnormal close reopens in place; only repeated failure tells Django", async () => {
  const listener = new ProbeListener();
  const api = { listener, getOwnId: () => "acc-1" };
  const events = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async (_key, event) => events.push(event),
    restartDelaysMs: [0, 0],
  });
  manager.attach(KEY, api, "acc-1");
  for (let i = 0; i < 2; i += 1) {
    listener.ws = null;
    listener.emit("closed", 1006);
    await new Promise((r) => setTimeout(r, 5));
  }
  assert.equal(listener.starts, 3);
  assert.equal(events.length, 0);
  listener.ws = null;
  listener.emit("closed", 1006);
  assert.equal(manager.state(KEY).live, false);
  assert.equal(events[0].type, "restriction");
  assert.equal(events[0].restriction.kind, "disconnected");
});

test("another Zalo Web/PC taking over (3000) or a kick (3003) is never reopened", async () => {
  for (const code of [3000, 3003]) {
    const listener = new ProbeListener();
    const api = { listener, getOwnId: () => "acc-1" };
    const events = [];
    const manager = new SessionManager({
      createZalo: () => ({}),
      emit: async (_key, event) => events.push(event),
      restartDelaysMs: [0],
    });
    manager.attach(KEY, api, "acc-1");
    listener.emit("closed", code);
    await new Promise((r) => setTimeout(r, 5));
    assert.equal(listener.starts, 1);
    assert.equal(events.length, 1);
  }
});

test("a restored session catches up over the configured window", async () => {
  const listener = new ProbeListener();
  const api = { listener, getOwnId: () => "acc-1" };
  const { createZalo } = fakeZaloFactory(api);
  const events = [];
  const manager = new SessionManager({
    createZalo,
    emit: async (_key, event) => events.push(event),
    catchupMs: 3 * 60 * 60_000,
  });
  const result = await manager.restore(KEY, JSON.stringify({ cookie: [], imei: "imei-1", userAgent: "UA" }));
  assert.equal(result.ok, true);
  listener.history = [userMsg("missed-at-11-26", Date.now() - 2 * 60 * 60_000)];
  assert.equal(await manager.probe(KEY), "answered");
  assert.deepEqual(events.map((e) => e.message.msg_id), ["missed-at-11-26"]);
  manager.stop(KEY);
});

test("being added to a group is told to Django with who did it, even off the allowlist", async () => {
  const api = fakeApi({ ownId: "me-1" });
  api.getUserInfo = async () => ({
    changed_profiles: { "u-son": { displayName: "Nguyễn Thế Sơn" } },
  });
  const events = [];
  const manager = new SessionManager({
    createZalo: () => ({}),
    emit: async (key, event) => events.push(event),
  });
  manager.attach(KEY, api, "me-1");
  // A brand new group is never on the allowlist yet, so this must not be filtered out.
  api.listener.emit("group_event", {
    type: "join",
    threadId: "g-new",
    data: {
      groupName: "CSKH ZALO B2B",
      sourceId: "u-son",
      updateMembers: [{ id: "me-1", dName: "Tro Ly Sonai" }],
    },
  });
  await new Promise((resolve) => setTimeout(resolve, 5));
  assert.equal(events.length, 1);
  assert.equal(events[0].event, "added_to_group");
  assert.equal(events[0].actor_id, "u-son");
  assert.equal(events[0].actor_name, "Nguyễn Thế Sơn");
  // Someone else joining the same group is not our business.
  api.listener.emit("group_event", {
    type: "join",
    threadId: "g-new",
    data: { sourceId: "u-son", updateMembers: [{ id: "u2" }] },
  });
  await new Promise((resolve) => setTimeout(resolve, 5));
  assert.equal(events.length, 1);
});

test("groupSend mentions someone named inside the body as well as @All", async () => {
  const bodies = [];
  const api = fakeApi({
    sendImpl: async (body) => {
      bodies.push(body);
      return { message: { msgId: 7, cliMsgId: 8 }, attachment: [] };
    },
  });
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, api, "acc-1");
  const result = await manager.sendGroup(KEY, "g1", "Em được @Anh Sơn đưa vào nhóm ạ", {
    mentionUid: "-1",
    mentionName: "All",
    mentions: [{ uid: "u-son", name: "Anh Sơn" }],
  });
  assert.equal(result.body.ok, true);
  const mentions = bodies[0].mentions;
  assert.equal(mentions.length, 2);
  assert.deepEqual(mentions[0], { uid: "-1", pos: 0, len: 4 });
  assert.equal(mentions[1].uid, "u-son");
  assert.equal(bodies[0].msg.slice(mentions[1].pos, mentions[1].pos + mentions[1].len), "@Anh Sơn");
});

test("groupSend ignores a mention whose name is not written in the text", async () => {
  const bodies = [];
  const api = fakeApi({
    sendImpl: async (body) => {
      bodies.push(body);
      return { message: { msgId: 7 }, attachment: [] };
    },
  });
  const manager = new SessionManager({ createZalo: () => ({}), emit: async () => {} });
  manager.attach(KEY, api, "acc-1");
  await manager.sendGroup(KEY, "g1", "dạ em chào cả nhà", {
    mentions: [{ uid: "u-son", name: "Anh Sơn" }],
  });
  assert.equal(bodies[0].mentions, undefined);
});
