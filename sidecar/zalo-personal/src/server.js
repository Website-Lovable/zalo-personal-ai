// HTTP API used only by Django (internal network). Every /v1 request must be signed.
import http from "node:http";

import { makeFence, STANDBY_BLOCKED } from "./fence.js";
import { SessionManager } from "./sessions.js";
import { signedHeaders, verify } from "./signing.js";

const MAX_BODY = 64 * 1024;
// A designed picture (apps/design) travels as base64 JPEG: ~300 KB, capped well above that.
const MAX_IMAGE_BODY = 6 * 1024 * 1024;
// A recorded song (apps/music) travels as base64 mp3: ~1.5 MB for 75 s, capped above that.
const MAX_FILE_BODY = 12 * 1024 * 1024;
// Tên file được phép gửi 1-1: không có dấu gạch chéo, không ký tự điều khiển, đuôi nằm trong
// danh sách. Trước đây chỉ nhận ".mp3" nên file quà .html bị từ chối (lộ ra 17/12/2026: khách
// nhận được link thay vì file).
const ALLOWED_FILE_NAME = /^[^\\/\u0000-\u001f]{1,100}\.(?:mp3|html|htm|pdf|docx|xlsx|png|jpg|jpeg)$/i;
const KEY = "[0-9a-fA-F-]{36}";
const ROUTES = [
  ["POST", new RegExp(`^/v1/sessions/(${KEY})/login$`), "login"],
  ["POST", new RegExp(`^/v1/sessions/(${KEY})/login/([0-9a-fA-F-]{36})/status$`), "status"],
  ["POST", new RegExp(`^/v1/sessions/(${KEY})/restore$`), "restore"],
  ["POST", new RegExp(`^/v1/sessions/(${KEY})/state$`), "state"],
  ["POST", new RegExp(`^/v1/sessions/(${KEY})/send$`), "send"],
  ["POST", new RegExp(`^/v1/sessions/(${KEY})/groups/send$`), "groupSend"],
  ["PUT", new RegExp(`^/v1/sessions/(${KEY})/groups/allowlist$`), "groupAllowlist"],
  ["POST", new RegExp(`^/v1/sessions/(${KEY})/groups/sync$`), "groupSync"],
  ["POST", new RegExp(`^/v1/sessions/(${KEY})/typing$`), "typing"],
  ["POST", new RegExp(`^/v1/sessions/(${KEY})/react$`), "react"],
  ["POST", new RegExp(`^/v1/sessions/(${KEY})/sticker$`), "sticker"],
  ["POST", new RegExp(`^/v1/sessions/(${KEY})/image$`), "image"],
  ["POST", new RegExp(`^/v1/sessions/(${KEY})/file$`), "file"],
  ["DELETE", new RegExp(`^/v1/sessions/(${KEY})$`), "stop"],
];

function readBody(req, limit = MAX_BODY) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > limit) {
        reject(new Error("too large"));
        req.destroy();
      } else chunks.push(chunk);
    });
    req.on("end", () => resolve(Buffer.concat(chunks)));
    req.on("error", reject);
  });
}

function reply(res, status, body) {
  res.writeHead(status, { "content-type": "application/json" });
  res.end(JSON.stringify(body));
}

// Retry schedule for delivering an event to Django. It must outlast a web container restart
// (a deploy takes ~10-30 s): with the old 3 tries over ~3.5 s, inbound Zalo messages that
// arrived during a deploy were dropped (field report 02/12/2026). Django de-duplicates
// message events, so a retry after a slow-but-successful delivery is harmless.
export const EMIT_DELAYS_MS = [500, 1000, 2000, 4000, 8000, 15000, 15000, 15000, 30000];

export function makeEmitter({
  djangoUrl,
  secret,
  fetchImpl = fetch,
  log = () => {},
  delays = EMIT_DELAYS_MS,
  sleep = (ms) => new Promise((r) => setTimeout(r, ms)),
}) {
  return async function emit(key, event) {
    const body = JSON.stringify(event);
    const url = `${djangoUrl.replace(/\/$/, "")}/webhooks/zalo-personal/${key}/`;
    for (let attempt = 0; attempt <= delays.length; attempt += 1) {
      try {
        const response = await fetchImpl(url, {
          method: "POST",
          headers: signedHeaders(secret, body),
          body,
        });
        if (response.ok || (response.status >= 400 && response.status < 500)) return true;
      } catch {
        // retry below
      }
      if (attempt < delays.length) await sleep(delays[attempt]);
    }
    log("event delivery failed", key, event.type);
    return false;
  };
}

export function createServer({ manager, secret, toleranceSeconds = 300, fence = null }) {
  return http.createServer(async (req, res) => {
    const url = new URL(req.url, "http://sidecar");
    if (req.method === "GET" && url.pathname === "/healthz") {
      return reply(res, 200, {
        ok: true,
        sessions: manager.sessions.size,
        active: fence ? fence.isActive() : true,
      });
    }
    const route = ROUTES.find(([method, re]) => method === req.method && re.test(url.pathname));
    if (!route) return reply(res, 404, { error: "not_found" });
    let body;
    try {
      const limit =
        route[2] === "image" ? MAX_IMAGE_BODY : route[2] === "file" ? MAX_FILE_BODY : MAX_BODY;
      body = await readBody(req, limit);
    } catch {
      return reply(res, 413, { error: "too_large" });
    }
    if (!verify(secret, req.headers, body, toleranceSeconds)) {
      return reply(res, 401, { error: "bad_signature" });
    }
    let payload = {};
    try {
      payload = body.length ? JSON.parse(body.toString("utf8")) : {};
    } catch {
      return reply(res, 400, { error: "invalid_json" });
    }
    const [, re, name] = route;
    const [, key, extra] = url.pathname.match(re);
    if (fence && !fence.isActive() && STANDBY_BLOCKED.has(name)) {
      // Django maps this to SidecarStandby: retried later, never a restriction sign.
      return reply(res, 409, { error: "standby" });
    }
    try {
      switch (name) {
        case "login":
          return reply(res, 200, await manager.startLogin(key));
        case "status": {
          const status = manager.loginStatus(key, extra);
          return status ? reply(res, 200, status) : reply(res, 404, { error: "unknown_login" });
        }
        case "state":
          return reply(res, 200, manager.state(key));
        case "restore":
          return reply(res, 200, await manager.restore(key, String(payload.session ?? "")));
        case "send": {
          const text = String(payload.text ?? "");
          const threadId = String(payload.thread_id ?? "");
          if (!text || !threadId) return reply(res, 400, { error: "missing_fields" });
          const result = await manager.send(key, threadId, text);
          return reply(res, result.status, result.body);
        }
        case "groupSend": {
          const text = String(payload.text ?? "");
          const threadId = String(payload.thread_id ?? "");
          if (!text || !threadId) return reply(res, 400, { error: "missing_fields" });
          const mentionUid = payload.mention_uid ? String(payload.mention_uid) : undefined;
          const mentionName = payload.mention_name ? String(payload.mention_name).slice(0, 100) : undefined;
          const quote =
            payload.quote && typeof payload.quote === "object"
              ? {
                  msg_id: String(payload.quote.msg_id ?? ""),
                  // Zalo quotes by the sender's own id (cliMsgId); dropping it here made every
                  // quote fall back to msgId, which the Zalo client does not match.
                  cli_msg_id: String(payload.quote.cli_msg_id ?? ""),
                  from_id: String(payload.quote.from_id ?? ""),
                  text: String(payload.quote.text ?? "").slice(0, 500),
                  ts: Number(payload.quote.ts) || 0,
                }
              : undefined;
          const mentions = Array.isArray(payload.mentions)
            ? payload.mentions
                .filter((m) => m && m.uid && m.name)
                .slice(0, 10)
                .map((m) => ({ uid: String(m.uid), name: String(m.name).slice(0, 100) }))
            : undefined;
          const result = await manager.sendGroup(key, threadId, text, {
            mentionUid,
            mentionName,
            quote,
            mentions,
          });
          return reply(res, result.status, result.body);
        }
        case "groupAllowlist": {
          const groupIds = Array.isArray(payload.group_ids) ? payload.group_ids : [];
          return reply(res, 200, manager.setGroupAllowlist(key, groupIds));
        }
        case "groupSync": {
          const result = await manager.listGroups(key);
          return reply(res, result.status, result.body);
        }
        case "friendAccept": {
          const userId = String(payload.user_id ?? "");
          if (!userId) return reply(res, 400, { error: "missing_fields" });
          const result = await manager.acceptFriend(key, userId);
          return reply(res, result.status, result.body);
        }
        case "typing": {
          const threadId = String(payload.thread_id ?? "");
          if (!threadId) return reply(res, 400, { error: "missing_fields" });
          const result = await manager.typing(key, threadId);
          return reply(res, result.status, result.body);
        }
        case "react": {
          const threadId = String(payload.thread_id ?? "");
          const msgId = String(payload.msg_id ?? "");
          const cliMsgId = String(payload.cli_msg_id ?? "");
          const icon = String(payload.icon ?? "");
          if (!threadId || !msgId || !cliMsgId || !icon || icon.length > 20) {
            return reply(res, 400, { error: "missing_fields" });
          }
          const result = await manager.react(key, threadId, msgId, cliMsgId, icon);
          return reply(res, result.status, result.body);
        }
        case "sticker": {
          const threadId = String(payload.thread_id ?? "");
          const keyword = String(payload.keyword ?? "").trim().slice(0, 50);
          if (!threadId || !keyword) return reply(res, 400, { error: "missing_fields" });
          const result = await manager.sticker(key, threadId, keyword);
          return reply(res, result.status, result.body);
        }
        case "image": {
          const threadId = String(payload.thread_id ?? "");
          const data = typeof payload.image === "string" ? Buffer.from(payload.image, "base64") : null;
          const width = Number(payload.width) || 0;
          const height = Number(payload.height) || 0;
          if (!threadId || !data || !data.length || !width || !height) {
            return reply(res, 400, { error: "missing_fields" });
          }
          const result = await manager.sendImage(key, threadId, data, width, height);
          return reply(res, result.status, result.body);
        }
        case "file": {
          const threadId = String(payload.thread_id ?? "");
          const filename = String(payload.filename ?? "").trim();
          const data = typeof payload.data === "string" ? Buffer.from(payload.data, "base64") : null;
          // Allowed kinds: an mp3 the assistant recorded (apps/music) and the .html gift file
          // sent in a private chat (apps/gifts). The name is checked, not the bytes: no path
          // separator, no control character, one of these extensions.
          if (!threadId || !data || !data.length || !ALLOWED_FILE_NAME.test(filename)) {
            return reply(res, 400, { error: "missing_fields" });
          }
          const result = await manager.sendFile(key, threadId, data, filename);
          return reply(res, result.status, result.body);
        }
        case "stop":
          return reply(res, 200, { ok: true, stopped: manager.stop(key) });
        default:
          return reply(res, 404, { error: "not_found" });
      }
    } catch (error) {
      return reply(res, 502, { error: String(error?.name ?? "error") });
    }
  });
}

async function main() {
  const secret = process.env.ZALO_PERSONAL_SIDECAR_SECRET ?? "";
  if (secret.length < 32) {
    console.error("ZALO_PERSONAL_SIDECAR_SECRET must be at least 32 characters");
    process.exit(1);
  }
  const { Zalo } = await import("zca-js");
  const log = (...args) => console.log(new Date().toISOString(), ...args);
  const manager = new SessionManager({
    // checkUpdate=false: no call to the npm registry; logging=false: keep content out of logs
    createZalo: () => new Zalo({ selfListen: true, checkUpdate: false, logging: false }),
    emit: makeEmitter({
      djangoUrl: process.env.ZALO_PERSONAL_DJANGO_URL ?? "http://web:8000",
      secret,
      log,
    }),
    log,
    presenceMs: Number(process.env.ZALO_PERSONAL_PRESENCE_SECONDS ?? 120) * 1000,
    sessionSaveMs: Number(process.env.ZALO_PERSONAL_SESSION_SAVE_SECONDS ?? 1800) * 1000,
    // 15/12/2026: detect a silently dead Zalo socket and answer messages missed meanwhile.
    probeMs: Number(process.env.ZALO_PERSONAL_PROBE_SECONDS ?? 120) * 1000,
    catchupMs: Number(process.env.ZALO_PERSONAL_CATCHUP_MINUTES ?? 180) * 60_000,
  });
  const statusUrl = process.env.ZALO_PERSONAL_CLUSTER_STATUS_URL ?? "";
  const fence = statusUrl ? makeFence({ statusUrl, manager, log }) : null;
  if (fence) fence.start(Number(process.env.ZALO_PERSONAL_CLUSTER_CHECK_MS ?? 5000));
  const port = Number(process.env.PORT ?? 3100);
  createServer({
    manager,
    secret,
    fence,
    toleranceSeconds: Number(process.env.ZALO_PERSONAL_SIGNATURE_TOLERANCE_SECONDS ?? 300),
  }).listen(port, () => log(`zalo-personal sidecar listening on :${port}`));
}

if (import.meta.url === `file://${process.argv[1]}`) {
  main();
}
