"""Decide whether this machine is the active one (two-machine cold standby).

Run one per machine when CLUSTER_ENABLED is on (docker-compose.cluster.yml, service
``cluster``). Design: common/cluster.py. Operation: docs/VAN_HANH_2_MAY.md.

Each round the guard asks the PUBLIC status page (through Cloudflare) who is serving:

- ``self``  : this machine answered. Fine.
- ``other`` : the other machine answered. A standby stays standby; an active machine steps
              down at once (both serving = split, the main machine wins back after its wait).
- ``none``  : Cloudflare answered HTTP 530 (no machine connected). A standby takes over after
              CLUSTER_FAILOVER_AFTER_SECONDS (30 s on the main machine, 5 min on the standby).
- ``error`` : could not tell (this machine's internet is down?). Never a reason to take over.

An active machine that has not seen ``self`` for CLUSTER_SELF_DEMOTE_AFTER_SECONDS steps
down, so it does not keep the Zalo session while the other machine takes over.

Taking over first restores the newest backup made by the other machine when it is newer than
this machine's own newest backup (the restore itself runs in the backup container, which has
the PostgreSQL tools; see deploy/scripts/backup_loop.sh).
"""

from __future__ import annotations

import json
import logging
import re
import signal
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

from common import cluster

logger = logging.getLogger("common.cluster")

# zalo_ai_<NODE>_<YYYYmmdd_HHMMSS>.sql.gz ; files from before two-machine mode have no node.
BACKUP_RE = re.compile(r"^zalo_ai_(?:(?P<node>[A-Za-z0-9-]+)_)?(?P<ts>\d{8}_\d{6})\.sql\.gz$")
LEGACY = ""


def local_web_healthy(url: str, timeout: float = 3.0) -> bool:
    if not url:
        return True
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 - our URL
            return 200 <= response.status < 300
    except Exception:  # noqa: BLE001
        return False


def probe_public(url: str, node: str, timeout: float = 8.0) -> str:
    """``self`` | ``other`` | ``none`` | ``error`` (see the module docstring)."""
    if not url.startswith(("https://", "http://")):
        return "error"
    request = urllib.request.Request(url, headers={"User-Agent": "zalo-ai-cluster-guard"})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            body = json.loads(response.read(4096) or b"{}")
    except urllib.error.HTTPError as exc:
        # 530 = Cloudflare reached, no tunnel connector (error 1033). Only this is "nobody".
        return "none" if exc.code == 530 else "error"
    except Exception:  # noqa: BLE001 - timeouts, DNS, our own internet down
        return "error"
    served_by = str(body.get("node") or "")
    if not served_by:
        return "error"
    return "self" if served_by == node else "other"


@dataclass(frozen=True)
class Backup:
    path: Path
    node: str
    ts: str


def list_backups(folder: str) -> list[Backup]:
    found = []
    try:
        entries = list(Path(folder).iterdir())
    except OSError:
        return []
    for path in entries:
        match = BACKUP_RE.match(path.name)
        if match:
            found.append(Backup(path, match.group("node") or LEGACY, match.group("ts")))
    return sorted(found, key=lambda b: b.ts)


def pick_restore(backups: list[Backup], node: str, preferred: bool) -> Backup | None:
    """The other machine's newest backup, if it is newer than this machine's own newest.

    Backups from before two-machine mode (no node in the name) were made by the main
    machine, so they count as its own there and as "the other machine's" on the standby.
    """

    def mine(b: Backup) -> bool:
        return b.node == node or (b.node == LEGACY and preferred)

    own = [b for b in backups if mine(b)]
    other = [b for b in backups if not mine(b)]
    if not other:
        return None
    newest_other = other[-1]
    if own and own[-1].ts >= newest_other.ts:
        return None
    return newest_other


def database_has_data() -> bool:
    from apps.accounts.models import Tenant

    return Tenant.objects.exists()


def request_restore(backup: Backup, state_dir: str, timeout: float, sleep=time.sleep) -> bool:
    """Ask the backup container to load ``backup`` into this machine's database and wait."""
    state = Path(state_dir)
    state.mkdir(parents=True, exist_ok=True)
    done, failed = state / "restore-done", state / "restore-failed"
    for leftover in (done, failed):
        leftover.unlink(missing_ok=True)
    (state / "restore-request").write_text(backup.path.name)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if done.exists() and done.read_text().strip() == backup.path.name:
            return True
        if failed.exists():
            logger.error("cluster: restore of %s failed: %s", backup.path.name, failed.read_text())
            return False
        sleep(2)
    logger.error("cluster: restore of %s timed out", backup.path.name)
    return False


def on_promoted() -> None:
    """This machine just became the active one: pick up work left unfinished."""
    from apps.ai_engine.recovery import requeue_stalled_replies

    try:
        count = requeue_stalled_replies()
        if count:
            logger.warning("cluster: re-queued %s delayed replies", count)
    except Exception:  # noqa: BLE001
        logger.exception("cluster: could not re-queue stalled replies")
    if settings.ZALO_PERSONAL_UNOFFICIAL_ENABLED:
        try:  # optional package (removable, Blueprint B2)
            from apps.channels.providers.personal_unofficial.tasks import (
                ensure_personal_sessions,
            )
        except ImportError:
            return
        try:
            # A few seconds later: the sidecar notices it is active on its next status check.
            ensure_personal_sessions.apply_async(countdown=10)
        except Exception:  # noqa: BLE001
            logger.exception("cluster: could not queue the personal-session keep-alive")


class Guard:
    def __init__(
        self,
        *,
        node: str,
        preferred: bool,
        failover_after: float,
        self_demote_after: float,
        ttl: float,
        public_url: str,
        health_url: str = "",
        backup_dir: str = "/backups",
        state_dir: str = "/cluster",
        restore_timeout: float = 900,
        probe=probe_public,
        healthy=local_web_healthy,
        restore=request_restore,
        has_data=database_has_data,
        clock=time.monotonic,
    ):
        self.node, self.preferred = node, preferred
        self.failover_after, self.self_demote_after = failover_after, self_demote_after
        self.ttl, self.public_url, self.health_url = ttl, public_url, health_url
        self.backup_dir, self.state_dir = backup_dir, state_dir
        self.restore_timeout = restore_timeout
        self.probe, self.healthy, self.restore, self.has_data = probe, healthy, restore, has_data
        self.clock = clock
        self.leader = False
        self.unserved_since: float | None = None  # standby: first "none" in a row
        self.unseen_since: float | None = None  # active: first round without "self"
        self.last_purge = 0.0

    def resume_state(self) -> None:
        """After a restart of the guard, carry on as active if the local lease is still live."""
        try:
            self.leader = cluster.holds(cluster.PRIMARY, self.node)
        except Exception:  # noqa: BLE001
            self.leader = False
        if self.leader:
            self.unseen_since = self.clock()

    def step(self) -> bool:
        now = self.clock()
        healthy = self.healthy(self.health_url)
        seen = self.probe(self.public_url, self.node)
        if self.leader:
            self._step_active(now, healthy, seen)
        else:
            self._step_standby(now, healthy, seen)
        return self.leader

    def _step_active(self, now, healthy, seen) -> None:
        if not healthy:
            return self.demote("local web is unhealthy")
        if seen == "other":
            return self.demote("the other machine is serving too")
        if seen == "self":
            self.unseen_since = None
        else:
            self.unseen_since = self.unseen_since or now
            if now - self.unseen_since >= self.self_demote_after:
                return self.demote(f"site not served by this machine for {self.self_demote_after}s")
        try:
            if not cluster.holds(cluster.PRIMARY, self.node):
                # Released by ``cluster_guard --standby`` (switch back) or lapsed.
                return self.demote("lease released or lapsed")
            if not cluster.try_acquire(cluster.PRIMARY, self.node, self.ttl):
                return self.demote("could not renew the local lease")
        except Exception:  # noqa: BLE001
            logger.warning("cluster: local database error", exc_info=True)
            return self.demote("local database error")
        if now - self.last_purge > 3600:
            self.last_purge = now
            try:
                cluster.purge_expired_claims()
            except Exception:  # noqa: BLE001
                logger.warning("cluster: purge failed", exc_info=True)

    def _step_standby(self, now, healthy, seen) -> None:
        if seen != "none" or not healthy:
            self.unserved_since = None
            return
        self.unserved_since = self.unserved_since or now
        if now - self.unserved_since >= self.failover_after:
            self.promote()

    def promote(self) -> bool:
        backup = pick_restore(list_backups(self.backup_dir), self.node, self.preferred)
        if backup is not None:
            logger.warning("cluster: restoring %s before taking over", backup.path.name)
            if not self.restore(backup, self.state_dir, self.restore_timeout):
                self.unserved_since = None  # try again after another full wait
                return False
            _audit("cluster.restored", self.node, backup=backup.path.name)
        elif not self.preferred and not self.has_data():
            logger.error("cluster: no backup to restore and the database is empty; not taking over")
            self.unserved_since = None
            return False
        cluster.force_acquire(cluster.PRIMARY, self.node, self.ttl)
        self.leader = True
        self.unserved_since = None
        self.unseen_since = self.clock()
        logger.warning("cluster: %s is now the ACTIVE machine", self.node)
        _audit("cluster.promoted", self.node)
        on_promoted()
        return True

    def demote(self, why: str) -> None:
        self.leader = False
        self.unseen_since = None
        try:
            cluster.release(cluster.PRIMARY, self.node)
        except Exception:  # noqa: BLE001 - the lease lapses by itself anyway
            logger.warning("cluster: could not release the lease", exc_info=True)
        logger.warning("cluster: %s is now on STANDBY (%s)", self.node, why)
        _audit("cluster.demoted", self.node, reason=why)

    def shutdown(self) -> None:
        """Container stopping: let the lease lapse on its own (a quick restart keeps serving)."""


def _audit(action: str, node: str, **changes) -> None:
    try:
        from common.audit import log_action

        log_action(action, changes={"node": node, **changes})
    except Exception:  # noqa: BLE001 - audit must never stop the guard
        logger.warning("cluster: audit failed", exc_info=True)


def guard_from_settings() -> Guard:
    return Guard(
        node=cluster.node_name(),
        preferred=settings.CLUSTER_PREFERRED,
        failover_after=settings.CLUSTER_FAILOVER_AFTER_SECONDS,
        self_demote_after=settings.CLUSTER_SELF_DEMOTE_AFTER_SECONDS,
        ttl=settings.CLUSTER_LEASE_SECONDS,
        public_url=settings.CLUSTER_PUBLIC_STATUS_URL,
        health_url=settings.CLUSTER_HEALTH_URL,
        backup_dir=settings.CLUSTER_BACKUP_DIR,
        state_dir=settings.CLUSTER_STATE_DIR,
        restore_timeout=settings.CLUSTER_RESTORE_TIMEOUT_SECONDS,
    )


class Command(BaseCommand):
    help = "Decide whether this machine is the active one (two-machine cold standby)."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="One round, then exit.")
        parser.add_argument(
            "--standby",
            action="store_true",
            help="Step down now (switching back to the main machine), then exit.",
        )

    def handle(self, *args, once=False, standby=False, **options):
        if not cluster.enabled():
            self.stdout.write("CLUSTER_ENABLED is off: nothing to guard.")
            if once or standby:
                return
            while True:  # keep the container quiet instead of restart-looping
                time.sleep(3600)
        guard = guard_from_settings()
        if standby:
            guard.demote("asked by the operator")
            self.stdout.write(f"{guard.node} is on standby.")
            return
        guard.resume_state()
        stopping = []
        signal.signal(signal.SIGTERM, lambda *_: stopping.append(True))
        signal.signal(signal.SIGINT, lambda *_: stopping.append(True))
        self.stdout.write(f"cluster guard for node {guard.node} (preferred={guard.preferred})")
        while not stopping:
            if not once:
                close_old_connections()  # reconnect after a database restart
            guard.step()
            if once:
                break
            deadline = time.monotonic() + settings.CLUSTER_RENEW_SECONDS
            while not stopping and time.monotonic() < deadline:
                time.sleep(0.1)
        guard.shutdown()
