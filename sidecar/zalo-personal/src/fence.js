// Two-machine mode (docs/VAN_HANH_2_MAY.md): only the ACTIVE machine may hold Zalo sessions.
// The sidecar asks its own Django (`/cluster/status/`) every few seconds. When this machine
// is on standby, or Django cannot be reached several times in a row, the sidecar closes every
// session it holds (listener only: the login itself stays valid, so the active machine can
// restore it without a QR) and refuses anything that would open or use one.
// Without ZALO_PERSONAL_CLUSTER_STATUS_URL the fence is off and the sidecar is always active.

export const STANDBY_BLOCKED = new Set([
  "login",
  "status",
  "restore",
  "send",
  "groupSend",
  "groupSync",
  "typing",
  "react",
  "sticker",
  "image",
  "file",
]);

export function makeFence({
  statusUrl,
  manager,
  fetchImpl = fetch,
  log = () => {},
  failuresToStandby = 3,
  timeoutMs = 3000,
}) {
  let active = false;
  let failures = 0;

  function setActive(next, why) {
    if (next === active) return;
    active = next;
    if (active) {
      log(`cluster: this machine is ACTIVE (${why}); Django will restore sessions`);
    } else {
      const stopped = manager.stopAll();
      log(`cluster: this machine is on STANDBY (${why}); closed ${stopped} session(s)`);
    }
  }

  async function check() {
    try {
      const response = await fetchImpl(statusUrl, { signal: AbortSignal.timeout(timeoutMs) });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const body = await response.json();
      failures = 0;
      setActive(body?.leader === true, body?.leader === true ? "leader" : "not leader");
    } catch (error) {
      failures += 1;
      if (failures >= failuresToStandby) {
        setActive(false, `status unreachable: ${String(error?.message ?? error).slice(0, 80)}`);
      }
    }
    return active;
  }

  return {
    isActive: () => active,
    check,
    start(intervalMs = 5000) {
      check();
      return setInterval(check, intervalMs);
    },
  };
}
