// Live personal Zalo sessions, in memory only. Django keeps the encrypted copy of each session
// and restores it here after a restart. Never log message text, cookies or QR codes.
import { randomUUID } from "node:crypto";

import { classifyClose, classifyError } from "./classify.js";

//: zca-js FriendEventType.REQUEST = 2 (lời mời kết bạn gửi tới tài khoản này).
export const FRIEND_EVENT_REQUEST = 2;

export const LoginState = {
  PENDING: "pending",
  SCANNED: "scanned",
  CONFIRMED: "confirmed",
  EXPIRED: "expired",
  FAILED: "failed",
};

// zca-js LoginQRCallbackEventType
const QR_GENERATED = 0;
const QR_EXPIRED = 1;
const QR_SCANNED = 2;
const QR_DECLINED = 3;
const GOT_LOGIN_INFO = 4;

const THREAD_USER = 0; // zca-js ThreadType.User

// Zalo refuses a getGroupInfo call with too many ids at once; ask in batches of this size.
const GROUP_INFO_BATCH = 50;
const THREAD_GROUP = 1; // zca-js ThreadType.Group
const QR_TTL_MS = 100_000;
const LOGIN_KEEP_MS = 10 * 60_000;

// zca-js GroupEventType values we react to (see node_modules/zca-js/dist/models/GroupEvent.js).
const GROUP_EVENT_REMOVE_MEMBER = "remove_member";
const GROUP_EVENT_BLOCK_MEMBER = "block_member";
//: zca-js GroupEventType.JOIN - someone added a member (this account included) to a group.
const GROUP_EVENT_JOIN = "join";

function threadTypeFor(type) {
  return type === THREAD_GROUP ? "group" : "user";
}

// Only groups the owner has turned on in Django ever leave this process (Phase: Nhóm Zalo,
// decision 02/12/2026 "chỉ nhóm đã bật"). ``allowedGroupIds`` is pushed down by Django
// through PUT /v1/sessions/:key/groups/allowlist; content of a group not on the list never
// reaches ``emit``, matching the existing 1-1 privacy boundary ("group content never leaves").
export function isGroupAllowed(allowedGroupIds, groupId) {
  return allowedGroupIds instanceof Set && allowedGroupIds.has(String(groupId));
}

// Photo, video, file, link...: zca-js gives an object with href/thumb/title/description.
// Only plain strings and http(s) links are passed on; Django decides what to do with them.
export function attachmentOf(content) {
  if (!content || typeof content !== "object") return null;
  const str = (v, max) => (typeof v === "string" ? v.slice(0, max) : "");
  const link = (v) => (typeof v === "string" && /^https?:\/\//i.test(v) ? v.slice(0, 2000) : "");
  const out = {
    href: link(content.href),
    thumb: link(content.thumb),
    title: str(content.title, 1000),
    description: str(content.description, 1000),
  };
  return out.href || out.thumb || out.title || out.description ? out : null;
}

export class SessionManager {
  /**
   * @param {object} deps
   * @param {() => object} deps.createZalo  returns a zca-js `Zalo` instance
   * @param {(key: string, event: object) => Promise<void>} deps.emit  posts an event to Django
   * @param {(...args: unknown[]) => void} [deps.log]
   */
  constructor({
    createZalo,
    emit,
    log = () => {},
    presenceMs = 0,
    sessionSaveMs = 0,
    probeMs = 0,
    probeTimeoutMs = 20_000,
    catchupMs = 0,
    restartDelaysMs = [5_000, 15_000, 45_000],
  }) {
    this.createZalo = createZalo;
    this.emit = emit;
    this.log = log;
    // Owner's rule 13/12/2026 (bộ não V5.9): a connected account shows "online" 24/7 and its
    // login is kept fresh. ``presenceMs`` > 0 pings Zalo's presence + keepalive endpoints on
    // that interval (what Zalo Web does while its tab is open); ``sessionSaveMs`` > 0 sends
    // the refreshed cookies back to Django so a restore after a restart does not use the
    // cookies captured at QR time days ago (they expire: ch 4/16/17 on 09/12). 0 = off.
    this.presenceMs = presenceMs;
    this.sessionSaveMs = sessionSaveMs;
    // Bug 15/12/2026 ("AI chỉ trả lời khi mở Zalo trên điện thoại"): the Zalo socket can die
    // without a close event (half-open TCP after a network blip, sleep, router or Zalo-side
    // drop). The session then still looked "live" here and to Django's keep-alive, but no
    // message ever arrived again; messages sent while a connection was down were lost too.
    // ``probeMs`` > 0 asks Zalo for the latest 1-1 messages on that interval over the socket:
    // no answer twice in a row on a socket that answered before = dead socket -> reopen it.
    // The answer doubles as a catch-up: inbound messages newer than ``catchupMs`` ago that
    // Django has not seen yet (Django de-duplicates by message id) are forwarded and answered.
    this.probeMs = probeMs;
    this.probeTimeoutMs = probeTimeoutMs;
    this.catchupMs = catchupMs;
    // An abnormal close (1006, network) first reopens the socket in place with the same
    // login, so a short blip needs no full re-login; only after these tries Django is told.
    this.restartDelaysMs = restartDelaysMs;
    this.logins = new Map();
    this.sessions = new Map();
    this.groupAllowlists = new Map(); // key -> Set(groupId)
  }

  // One presence beat: show the account as online and keep the web login alive. Never stops
  // the session itself: a dead login is noticed by the listener closing or by a send.
  async presenceTick(key) {
    const entry = this.sessions.get(key);
    if (!entry) return { ok: false, error: "no_session" };
    const result = { ok: true, online: false, keepalive: false };
    try {
      if (typeof entry.api.updateActiveStatus === "function") {
        await entry.api.updateActiveStatus(true);
        result.online = true;
      }
    } catch (error) {
      result.ok = false;
      this.log("presence ping failed", key, error?.name ?? "error");
    }
    try {
      if (typeof entry.api.keepAlive === "function") {
        await entry.api.keepAlive();
        result.keepalive = true;
      }
    } catch (error) {
      result.ok = false;
      this.log("keepalive failed", key, error?.name ?? "error");
    }
    entry.lastPresenceAt = Date.now();
    return result;
  }

  // Current login (cookies + imei + user agent) as the JSON Django stores encrypted.
  exportSession(key) {
    const entry = this.sessions.get(key);
    if (!entry || typeof entry.api.getContext !== "function") return "";
    try {
      const ctx = entry.api.getContext();
      const jar = ctx?.cookie;
      const cookies = typeof jar?.toJSON === "function" ? jar.toJSON()?.cookies : null;
      if (!Array.isArray(cookies) || !cookies.length || !ctx.imei || !ctx.userAgent) return "";
      // creation/lastAccessed change on every request: drop them so "changed" means a cookie
      // value or expiry really changed (otherwise every save would look new).
      const cleaned = cookies.map(({ creation, lastAccessed, ...rest }) => rest);
      return JSON.stringify({ cookie: cleaned, imei: ctx.imei, userAgent: ctx.userAgent });
    } catch {
      return "";
    }
  }

  // Push the refreshed login to Django when it changed since the last push.
  async saveSession(key) {
    const entry = this.sessions.get(key);
    if (!entry) return false;
    const session = this.exportSession(key);
    if (!session || session === entry.savedSession) return false;
    entry.savedSession = session;
    await this.emit(key, {
      type: "session_updated",
      account_id: entry.accountId,
      session,
    }).catch(() => {});
    return true;
  }

  startTimers(key, entry) {
    const timers = [];
    if (this.presenceMs > 0) {
      this.presenceTick(key).catch(() => {});
      timers.push(setInterval(() => this.presenceTick(key).catch(() => {}), this.presenceMs));
    }
    if (this.sessionSaveMs > 0) {
      // First save a minute after attach (cookies set by the first API calls), then on the
      // interval: cheap, and only sent when something changed.
      timers.push(setTimeout(() => this.saveSession(key).catch(() => {}), 60_000));
      timers.push(setInterval(() => this.saveSession(key).catch(() => {}), this.sessionSaveMs));
    }
    if (this.probeMs > 0) {
      timers.push(setInterval(() => this.probe(key).catch(() => {}), this.probeMs));
    }
    for (const timer of timers) timer.unref?.();
    entry.timers = timers;
  }

  clearTimers(entry) {
    for (const timer of entry?.timers ?? []) clearInterval(timer);
    if (entry) entry.timers = [];
  }

  // Django pushes this down whenever the owner turns a group on or off. Replaces the whole
  // list (not a diff), so a group dropped from it stops being forwarded immediately.
  setGroupAllowlist(key, groupIds) {
    this.groupAllowlists.set(key, new Set((groupIds || []).map(String)));
    return { ok: true };
  }

  startLogin(key) {
    for (const [id, login] of this.logins) {
      if (login.key === key && login.abort) login.abort();
      if (login.key === key) this.logins.delete(id);
    }
    const loginId = randomUUID();
    const login = {
      key,
      state: LoginState.PENDING,
      expiresAt: new Date(Date.now() + QR_TTL_MS),
      accountId: "",
      displayName: "",
      session: "",
      error: "",
      abort: null,
    };
    this.logins.set(loginId, login);
    setTimeout(() => this.logins.delete(loginId), LOGIN_KEEP_MS).unref();

    return new Promise((resolve, reject) => {
      let qrSent = false;
      const zalo = this.createZalo();
      const callback = (event) => {
        if (event.actions?.abort) login.abort = event.actions.abort;
        switch (event.type) {
          case QR_GENERATED:
            qrSent = true;
            resolve({
              login_id: loginId,
              qr_image: `data:image/png;base64,${event.data.image}`,
              expires_at: login.expiresAt.toISOString(),
            });
            break;
          case QR_SCANNED:
            login.state = LoginState.SCANNED;
            login.displayName = String(event.data?.display_name ?? "");
            break;
          case QR_EXPIRED:
            login.state = LoginState.EXPIRED;
            event.actions?.abort?.();
            break;
          case QR_DECLINED:
            login.state = LoginState.FAILED;
            login.error = "declined";
            event.actions?.abort?.();
            break;
          case GOT_LOGIN_INFO:
            login.session = JSON.stringify({
              cookie: event.data.cookie,
              imei: event.data.imei,
              userAgent: event.data.userAgent,
            });
            break;
          default:
            break;
        }
      };
      zalo
        .loginQR({}, callback)
        .then((api) => {
          login.accountId = String(api.getOwnId());
          login.state = LoginState.CONFIRMED;
          this.attach(key, api, login.accountId);
        })
        .catch((error) => {
          if (login.state !== LoginState.EXPIRED) {
            login.state = LoginState.FAILED;
            login.error = "login_failed";
          }
          this.log("login failed", key, error?.name ?? "error");
          if (!qrSent) reject(error);
        });
    });
  }

  loginStatus(key, loginId) {
    const login = this.logins.get(loginId);
    if (!login || login.key !== key) return null;
    const result = { state: login.state };
    if (login.state === LoginState.CONFIRMED) {
      Object.assign(result, {
        account_id: login.accountId,
        display_name: login.displayName,
        session: login.session,
      });
      this.logins.delete(loginId); // the session is handed over once
    }
    if (login.error) result.error = login.error;
    return result;
  }

  // Is there a live listener for this channel? Django asks this to notice a sidecar restart.
  state(key) {
    const entry = this.sessions.get(key);
    if (!entry) return { live: false };
    return {
      live: true,
      account_id: entry.accountId,
      connected: this.socketOpen(entry),
      last_alive_at: entry.lastAliveAt ? new Date(entry.lastAliveAt).toISOString() : null,
      restarts: entry.restarts ?? 0,
    };
  }

  async restore(key, session) {
    // Idempotent: a live session is kept as is. Logging in again would open a second
    // connection for the same account, which Zalo answers by closing one (code 3000).
    const live = this.sessions.get(key);
    if (live) return { ok: true, account_id: live.accountId, already: true };
    let credentials;
    try {
      credentials = JSON.parse(session);
    } catch {
      return { ok: false, restriction: "session_expired", error: "invalid session" };
    }
    try {
      const api = await this.createZalo().login(credentials);
      const accountId = String(api.getOwnId());
      // Re-attached after a restart or a drop: answer what came in while nobody listened.
      this.attach(key, api, accountId, { catchupFrom: Date.now() - this.catchupMs });
      return { ok: true, account_id: accountId };
    } catch (error) {
      return {
        ok: false,
        restriction: classifyError(error) ?? "session_expired",
        error: "restore failed",
      };
    }
  }

  // One Zalo message -> one event for Django. ``catchup`` marks a message fetched after a
  // (re)connect rather than pushed live; Django drops those older than the channel's login.
  forward(key, entry, message, catchup = false) {
    const data = message.data ?? {};
    if (message.type === THREAD_GROUP) {
      const allowed = this.groupAllowlists.get(key);
      // Not bật trong Django: content never leaves this process, same boundary as before.
      // Also logged (id only, never content): an empty/missing allowlist here after this
      // process restarted and the owner never re-toggled bật/tắt looks identical to "not
      // bật" from inside this file, and used to go completely silent either way.
      if (!isGroupAllowed(allowed, message.threadId)) {
        this.log("group message dropped: not on allowlist", key, message.threadId);
        return;
      }
    } else if (message.type !== THREAD_USER) {
      return;
    }
    // uid "-1" is Zalo's sentinel for an "@all" mention (see zca-js handleMentions), which
    // addresses every member including this account, not a literal uid to match.
    const mentionsMe = Array.isArray(data.mentions)
      ? data.mentions.some((m) => {
          const uid = String(m?.uid ?? "");
          return uid === String(entry.accountId) || uid === "-1";
        })
      : false;
    const quote = data.quote
      ? {
          msg_id: String(data.quote.cliMsgId ?? data.quote.globalMsgId ?? ""),
          from_id: String(data.quote.ownerId ?? ""),
          text: typeof data.quote.msg === "string" ? data.quote.msg.slice(0, 2000) : "",
        }
      : null;
    return this.emit(key, {
      type: "message",
      event_id: `${key}:${data.msgId}`,
      account_id: entry.accountId,
      message: {
        thread_id: String(message.threadId),
        thread_type: threadTypeFor(message.type),
        from_id: String(data.uidFrom ?? ""),
        from_name: String(data.dName ?? ""),
        msg_id: String(data.msgId ?? ""),
        cli_msg_id: String(data.cliMsgId ?? ""),
        text: typeof data.content === "string" ? data.content : null,
        msg_type: String(data.msgType ?? ""),
        attachment: attachmentOf(data.content),
        ts: Number(data.ts) || null,
        is_self: Boolean(message.isSelf),
        ...(catchup ? { catchup: true } : {}),
        ...(message.type === THREAD_GROUP
          ? { mentions_me: mentionsMe, quote, replies_to_me: Boolean(quote?.from_id === entry.accountId) }
          : {}),
      },
    }).catch(() => {});
  }

  attach(key, api, accountId, { catchupFrom = Date.now() } = {}) {
    this.stop(key);
    const entry = {
      api,
      accountId,
      catchupFrom,
      restarts: 0,
      probeAnswered: false,
      missedProbes: 0,
      // 23/12/2026: message id -> ts of every catch-up message already logged, so the probe
      // beat does not re-announce the same messages every two minutes (see "old_messages").
      catchupSeen: new Map(),
      pendingProbe: null,
      lastAliveAt: 0,
    };
    this.sessions.set(key, entry);
    const { listener } = api;
    listener.on("message", (message) => {
      entry.lastAliveAt = Date.now();
      this.forward(key, entry, message);
    });
    // Answer to our probe (cmd 510): proof the socket still works, plus the latest 1-1
    // messages. Only inbound/outbound 1-1 messages inside the catch-up window go on; Django
    // drops what it already has (same msg id), so a message is never answered twice.
    listener.on("old_messages", (messages, type) => {
      if (type !== THREAD_USER) return;
      entry.lastAliveAt = Date.now();
      entry.probeAnswered = true;
      entry.missedProbes = 0;
      entry.restarts = 0;
      entry.pendingProbe?.();
      entry.pendingProbe = null;
      const floor = Math.max(entry.catchupFrom ?? 0, Date.now() - this.catchupMs);
      const fresh = (Array.isArray(messages) ? messages : [])
        .filter((m) => m && m.type === THREAD_USER && Number(m.data?.ts) >= floor)
        .sort((a, b) => Number(a.data.ts) - Number(b.data.ts));
      // The probe answer repeats the whole window every beat, so counting it would print
      // "catch-up N message(s)" every two minutes for three hours and make a quiet channel
      // look like a message stuck in a loop (what it did on 22-23/12/2026). Only messages
      // this session has not announced yet are logged; all of them are still forwarded, and
      // Django keeps de-duplicating by message id so nothing is ever answered twice.
      const seen = entry.catchupSeen;
      for (const [id, ts] of seen) if (ts < floor) seen.delete(id);
      const idOf = (m) => String(m.data?.msgId ?? m.data?.cliMsgId ?? "");
      const unseen = fresh.filter((m) => !seen.has(idOf(m)));
      for (const m of fresh) {
        const id = idOf(m);
        if (id) seen.set(id, Number(m.data?.ts) || Date.now());
      }
      if (unseen.length) this.log("catch-up", key, `${unseen.length} message(s)`);
      for (const message of fresh) this.forward(key, entry, message, true);
    });
    // Socket (re)opened and ready: fetch what may have arrived while it was down.
    listener.on("cipher_key", () => {
      entry.lastAliveAt = Date.now();
      entry.connectedAt = Date.now();
      if (this.catchupMs > 0) {
        const timer = setTimeout(() => this.probe(key).catch(() => {}), 2_000);
        timer.unref?.();
      }
    });
    listener.on("group_event", (groupEvent) => {
      const allowed = this.groupAllowlists.get(key);
      const kind = String(groupEvent.type ?? "");
      // Being ADDED to a group is told to Django even for a group not on the allowlist (a new
      // group never is yet): only the group id, its name and who did the adding leave this
      // process - never a message. Django keeps the group off until the owner turns it on,
      // and the intro message then names the person who brought the assistant in.
      if (kind === GROUP_EVENT_JOIN) {
        const joined = Array.isArray(groupEvent.data?.updateMembers)
          ? groupEvent.data.updateMembers
          : [];
        if (!joined.some((m) => String(m?.id ?? m) === String(accountId))) return;
        const actorId = String(groupEvent.data?.sourceId ?? "");
        if (!actorId || actorId === String(accountId)) return;
        this.actorName(entry, actorId)
          .then((actorName) =>
            this.emit(key, {
              type: "group_event",
              account_id: accountId,
              thread_id: String(groupEvent.threadId),
              event: "added_to_group",
              group_name: String(groupEvent.data?.groupName ?? "").slice(0, 255),
              actor_id: actorId,
              actor_name: actorName,
            }),
          )
          .catch(() => {});
        return;
      }
      if (!isGroupAllowed(allowed, groupEvent.threadId)) return;
      if (kind !== GROUP_EVENT_REMOVE_MEMBER && kind !== GROUP_EVENT_BLOCK_MEMBER) return;
      const removed = Array.isArray(groupEvent.data?.updateMembers)
        ? groupEvent.data.updateMembers.map((m) => String(m?.id ?? m))
        : [];
      if (!removed.includes(String(accountId))) return; // someone else left/was removed
      this.emit(key, {
        type: "group_event",
        account_id: accountId,
        thread_id: String(groupEvent.threadId),
        event: "removed_from_group",
      }).catch(() => {});
    });
    // Khách trong nhóm chủ động kết bạn để nhận quà: Django quyết có đồng ý hay không
    // (chỉ mã người gửi rời khỏi máy, không có nội dung lời mời).
    listener.on("friend", (friendEvent) => {
      const type = Number(friendEvent?.type);
      if (type !== FRIEND_EVENT_REQUEST || friendEvent?.isSelf) return;
      const fromUid = String(friendEvent?.data?.fromUid ?? "");
      if (!fromUid || fromUid === String(accountId)) return;
      entry.lastAliveAt = Date.now();
      this.emit(key, {
        type: "friend_event",
        account_id: accountId,
        thread_id: fromUid,
        event: "friend_request",
      }).catch(() => {});
    });
    listener.on("closed", (code) => {
      if (this.sessions.get(key) !== entry) return;
      entry.pendingProbe = null;
      // A dropped socket (not a manual stop, not another Zalo Web/PC taking over, not a kick):
      // reopen it with the same login first. Only when that keeps failing does Django hear
      // of it (it then logs in again from the stored cookies and alerts the owner if that
      // fails too).
      const kind = classifyClose(code);
      // A socket that stayed up 10 minutes was healthy: a new drop starts a fresh count.
      if (entry.connectedAt && Date.now() - entry.connectedAt > 10 * 60_000) entry.restarts = 0;
      entry.connectedAt = 0;
      if (kind === "disconnected" && entry.restarts < this.restartDelaysMs.length) {
        const delay = this.restartDelaysMs[entry.restarts];
        entry.restarts += 1;
        this.log("listener closed, reopening", key, code, `try ${entry.restarts}`);
        const timer = setTimeout(() => {
          if (this.sessions.get(key) !== entry) return;
          try {
            listener.start();
          } catch (error) {
            this.log("listener reopen failed", key, error?.name ?? "error");
          }
        }, delay);
        timer.unref?.();
        return;
      }
      this.clearTimers(entry);
      this.sessions.delete(key);
      if (kind) {
        this.log("listener closed", key, code, kind);
        this.emit(key, {
          type: "restriction",
          account_id: accountId,
          restriction: { kind, detail: `listener closed (${code})` },
        }).catch(() => {});
      }
    });
    listener.on("error", (error) => this.log("listener error", key, error?.name ?? "error"));
    listener.start();
    this.startTimers(key, entry);
  }

  socketOpen(entry) {
    const ws = entry?.api?.listener?.ws;
    // readyState 1 = OPEN (ws / WebSocket). No ``ws`` field at all = a fake/older listener.
    return ws === undefined ? true : Boolean(ws && ws.readyState === 1);
  }

  // Liveness probe + catch-up. Returns "answered" | "silent" | "reopened" | "skipped".
  async probe(key) {
    const entry = this.sessions.get(key);
    const listener = entry?.api?.listener;
    if (!entry || typeof listener?.requestOldMessages !== "function") return "skipped";
    if (!this.socketOpen(entry) || entry.pendingProbe) return "skipped";
    const answered = await new Promise((resolve) => {
      const timer = setTimeout(() => {
        entry.pendingProbe = null;
        resolve(false);
      }, this.probeTimeoutMs);
      entry.pendingProbe = () => {
        clearTimeout(timer);
        resolve(true);
      };
      try {
        listener.requestOldMessages(THREAD_USER, null);
      } catch {
        clearTimeout(timer);
        entry.pendingProbe = null;
        resolve(false);
      }
    });
    if (answered) return "answered";
    if (this.sessions.get(key) !== entry) return "skipped";
    // Never answered on this socket yet: Zalo may simply not support it here; do not
    // tear a working socket down over that.
    if (!entry.probeAnswered) return "silent";
    entry.missedProbes += 1;
    if (entry.missedProbes < 2) return "silent";
    this.log("socket silent, reopening", key);
    entry.missedProbes = 0;
    entry.probeAnswered = false;
    const ws = listener.ws;
    try {
      // terminate(): a half-open socket would wait ~30 s for a close handshake that never
      // comes. The close event then reopens the socket (see "closed" in attach).
      if (ws && typeof ws.terminate === "function") ws.terminate();
      else ws?.close?.(4000);
    } catch {
      // already gone
    }
    return "reopened";
  }

  async send(key, threadId, text) {
    const entry = this.sessions.get(key);
    if (!entry) return { status: 409, body: { ok: false, error: "no_session" } };
    try {
      const response = await entry.api.sendMessage({ msg: text }, threadId, THREAD_USER);
      const messageId = response?.message?.msgId;
      return { status: 200, body: { ok: true, message_id: String(messageId ?? "") } };
    } catch (error) {
      const restriction = classifyError(error);
      if (restriction) this.stop(key);
      return {
        status: 200,
        body: {
          ok: false,
          error: String(error?.message ?? "send failed").slice(0, 200),
          ...(restriction ? { restriction } : {}),
        },
      };
    }
  }

  // The display name of whoever added this account to a group, so the intro message can @ them
  // by name. Best effort: an unknown name only means the intro names the owner instead.
  async actorName(entry, actorId) {
    try {
      const info = await entry.api.getUserInfo(actorId);
      const profile = info?.changed_profiles?.[actorId] ?? Object.values(info?.changed_profiles ?? {})[0];
      return String(profile?.displayName ?? profile?.zaloName ?? "").slice(0, 255);
    } catch {
      return "";
    }
  }

  // Group reply with an optional @mention and an optional quoted message (Phase: Nhóm Zalo).
  // ``mentionUid``/``mentionName`` put one @name at the very start of ``text``, which is how
  // every reply in a group is meant to read (always addressed to the person who asked).
  async sendGroup(key, threadId, text, { mentionUid, mentionName, quote, mentions } = {}) {
    const entry = this.sessions.get(key);
    if (!entry) return { status: 409, body: { ok: false, error: "no_session" } };
    const content = { msg: text };
    if (mentionUid && mentionName) {
      const label = `@${mentionName}`;
      content.msg = `${label} ${text}`;
      content.mentions = [{ uid: String(mentionUid), pos: 0, len: label.length }];
    }
    // Django may ask for more @mentions inside the body (the intro message names whoever
    // added the assistant to the group). The label "@<name>" is already written in the text,
    // so the position is found here, after the optional "@All " prefix was prepended.
    for (const extra of Array.isArray(mentions) ? mentions : []) {
      const uid = String(extra?.uid ?? "");
      const name = String(extra?.name ?? "");
      if (!uid || !name) continue;
      const label = `@${name}`;
      const pos = content.msg.indexOf(label, mentionUid && mentionName ? 1 : 0);
      if (pos < 0) continue;
      content.mentions = [...(content.mentions ?? []), { uid, pos, len: label.length }];
    }
    // zca-js reads ``content``/``msgType`` of the quoted message; leaving them out made every
    // quoted group send throw a TypeError ("reading 'thumb'") and the reply silently never
    // went out. The quoted message is described as plain text, which zca-js supports.
    const quoted =
      quote && quote.msg_id
        ? {
            content: String(quote.text ?? ""),
            msgType: "webchat",
            propertyExt: undefined,
            uidFrom: String(quote.from_id ?? ""),
            msgId: quote.msg_id,
            // Zalo trả về hai hệ mã cho cùng một tin: ``msgId`` (mã máy chủ) và ``cliMsgId``
            // (mã máy gửi). Tin trích dẫn đến dưới dạng ``cliMsgId``, nên phải giữ đúng mã đó.
            cliMsgId: quote.cli_msg_id || quote.msg_id,
            ts: Number(quote.ts) || Date.now(),
            ttl: 0,
          }
        : null;
    const attempt = async (withQuote) => {
      const body = withQuote && quoted ? { ...content, quote: quoted } : content;
      const response = await entry.api.sendMessage(body, threadId, THREAD_GROUP);
      return {
        status: 200,
        body: {
          ok: true,
          message_id: String(response?.message?.msgId ?? ""),
          cli_message_id: String(response?.message?.cliMsgId ?? ""),
        },
      };
    };
    const failure = (error) => {
      const restriction = classifyError(error);
      if (restriction) this.stop(key);
      return {
        status: 200,
        body: {
          ok: false,
          error: String(error?.message ?? "send failed").slice(0, 200),
          ...(restriction ? { restriction } : {}),
        },
      };
    };
    try {
      return await attempt(true);
    } catch (error) {
      // A reply that cannot quote still reaches the group: losing the answer is worse than
      // losing the little quote bubble.
      if (quoted && !classifyError(error)) {
        this.log("group send with quote failed, retrying without", key, error?.name ?? "error");
        try {
          return await attempt(false);
        } catch (retryError) {
          return failure(retryError);
        }
      }
      return failure(error);
    }
  }

  // Owner's full group list from Zalo itself (not just groups a message has arrived from),
  // so a newly-connected account's existing groups show up before anyone sends anything.
  async listGroups(key) {
    const entry = this.sessions.get(key);
    if (!entry) return { status: 409, body: { ok: false, error: "no_session" } };
    try {
      const all = await entry.api.getAllGroups();
      const ids = Object.keys(all?.gridVerMap ?? {});
      if (!ids.length) return { status: 200, body: { ok: true, groups: [] } };
      // Zalo rejects one getGroupInfo call carrying too many ids ("Tham số không hợp lệ"),
      // so an owner with 100+ groups got NO group list at all (field report 23/12/2026).
      // Ask in batches and merge; one failed batch only costs that batch's groups.
      const groups = [];
      const seen = new Set();
      const failed = [];
      for (let i = 0; i < ids.length; i += GROUP_INFO_BATCH) {
        const batch = ids.slice(i, i + GROUP_INFO_BATCH);
        let info;
        try {
          info = await entry.api.getGroupInfo(batch);
        } catch (error) {
          failed.push(String(error?.message ?? "batch failed").slice(0, 100));
          continue;
        }
        for (const g of Object.values(info?.gridInfoMap ?? {})) {
          const groupId = String(g.groupId);
          if (!groupId || seen.has(groupId)) continue;
          seen.add(groupId);
          groups.push({
            group_id: groupId,
            name: String(g.name ?? ""),
            member_count: Number(g.totalMember) || 0,
          });
        }
      }
      if (!groups.length && failed.length) {
        return { status: 200, body: { ok: false, error: failed[0] } };
      }
      // Partial result: say how many groups Zalo would not describe, never silently drop them.
      const missing = ids.length - groups.length;
      return { status: 200, body: { ok: true, groups, ...(missing > 0 ? { missing } : {}) } };
    } catch (error) {
      return {
        status: 200,
        body: { ok: false, error: String(error?.message ?? "list failed").slice(0, 200) },
      };
    }
  }

  async acceptFriend(key, userId) {
    const entry = this.sessions.get(key);
    if (!entry) return { status: 409, body: { ok: false, error: "no_session" } };
    try {
      await entry.api.acceptFriendRequest(String(userId));
      return { status: 200, body: { ok: true } };
    } catch (error) {
      return {
        status: 200,
        body: { ok: false, error: String(error?.message ?? "accept failed").slice(0, 200) },
      };
    }
  }

  async typing(key, threadId) {
    const entry = this.sessions.get(key);
    if (!entry) return { status: 409, body: { ok: false, error: "no_session" } };
    try {
      await entry.api.sendTypingEvent(threadId, THREAD_USER);
      return { status: 200, body: { ok: true } };
    } catch (error) {
      // Cosmetic only: never worth stopping the session or surfacing a restriction over this.
      return {
        status: 200,
        body: { ok: false, error: String(error?.message ?? "typing failed").slice(0, 200) },
      };
    }
  }

  // Drop a reaction (heart, haha, sad...) on a message the contact sent. Cosmetic: a
  // failure never stops the session. ``icon`` is a zca-js Reactions code such as "/-heart".
  async react(key, threadId, msgId, cliMsgId, icon) {
    const entry = this.sessions.get(key);
    if (!entry) return { status: 409, body: { ok: false, error: "no_session" } };
    try {
      await entry.api.addReaction(icon, {
        data: { msgId, cliMsgId },
        threadId,
        type: THREAD_USER,
      });
      return { status: 200, body: { ok: true } };
    } catch (error) {
      return {
        status: 200,
        body: { ok: false, error: String(error?.message ?? "reaction failed").slice(0, 200) },
      };
    }
  }

  // Send the first Zalo sticker found for a keyword ("haha", "chúc ngủ ngon"...).
  async sticker(key, threadId, keyword) {
    const entry = this.sessions.get(key);
    if (!entry) return { status: 409, body: { ok: false, error: "no_session" } };
    try {
      const found = await entry.api.searchSticker(keyword, 1);
      const first = Array.isArray(found) ? found[0] : null;
      if (!first) return { status: 200, body: { ok: false, error: "no_sticker" } };
      const response = await entry.api.sendSticker(
        { id: first.sticker_id, cateId: first.cate_id, type: first.type },
        threadId,
        THREAD_USER,
      );
      return { status: 200, body: { ok: true, message_id: String(response?.msgId ?? "") } };
    } catch (error) {
      const restriction = classifyError(error);
      if (restriction) this.stop(key);
      return {
        status: 200,
        body: {
          ok: false,
          error: String(error?.message ?? "sticker failed").slice(0, 200),
          restriction,
        },
      };
    }
  }

  // Send one JPEG picture 1-1 (a card the assistant designed). The bytes come from Django, so
  // zca-js needs no file on disk and no imageMetadataGetter: size is passed as metadata.
  async sendImage(key, threadId, data, width, height) {
    const entry = this.sessions.get(key);
    if (!entry) return { status: 409, body: { ok: false, error: "no_session" } };
    try {
      const response = await entry.api.sendMessage(
        {
          msg: "",
          attachments: [
            { data, filename: `thiet-ke-${Date.now()}.jpg`, metadata: { totalSize: data.length, width, height } },
          ],
        },
        threadId,
        THREAD_USER,
      );
      const sent = response?.attachment?.[0] ?? response?.message;
      const messageId = sent?.msgId ?? "";
      return { status: 200, body: { ok: true, message_id: String(messageId || `img-${Date.now()}`) } };
    } catch (error) {
      const restriction = classifyError(error);
      if (restriction) this.stop(key);
      return {
        status: 200,
        body: {
          ok: false,
          error: String(error?.message ?? "image failed").slice(0, 200),
          ...(restriction ? { restriction } : {}),
        },
      };
    }
  }

  // Send one file 1-1 (an mp3 song the assistant recorded, apps/music). The bytes come from
  // Django, so zca-js needs no file on disk: the size is passed as metadata.
  async sendFile(key, threadId, data, filename) {
    const entry = this.sessions.get(key);
    if (!entry) return { status: 409, body: { ok: false, error: "no_session" } };
    try {
      const response = await entry.api.sendMessage(
        { msg: "", attachments: [{ data, filename, metadata: { totalSize: data.length } }] },
        threadId,
        THREAD_USER,
      );
      const sent = response?.attachment?.[0] ?? response?.message;
      const messageId = String(sent?.msgId ?? "");
      return { status: 200, body: { ok: Boolean(messageId), message_id: messageId } };
    } catch (error) {
      const restriction = classifyError(error);
      if (restriction) this.stop(key);
      return {
        status: 200,
        body: {
          ok: false,
          error: String(error?.message ?? "file failed").slice(0, 200),
          restriction,
        },
      };
    }
  }

  // Close every session (two-machine mode: this machine went on standby). Listener only:
  // the Zalo login stays valid so the active machine can restore it without a QR.
  stopAll() {
    let stopped = 0;
    for (const key of [...this.sessions.keys()]) {
      if (this.stop(key)) stopped += 1;
    }
    for (const login of this.logins.values()) {
      try {
        login.abort?.();
      } catch {
        // already finished
      }
    }
    this.logins.clear();
    return stopped;
  }

  stop(key) {
    const entry = this.sessions.get(key);
    if (!entry) return false;
    this.clearTimers(entry);
    this.sessions.delete(key);
    try {
      entry.api.listener.stop();
    } catch {
      // already stopped
    }
    return true;
  }
}
