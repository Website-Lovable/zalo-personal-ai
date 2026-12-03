"""Two machines, one active: leader lease, guard, runner, status page."""

from __future__ import annotations

import subprocess
from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils import timezone

from common import cluster
from common.management.commands.cluster_guard import Guard, local_web_healthy
from common.management.commands.run_when_leader import Runner
from common.models import AuditLog, ClusterLease

pytestmark = pytest.mark.django_db

ON = override_settings(CLUSTER_ENABLED=True, CLUSTER_NODE_NAME="SONNGUYEN")


def _expire(name="primary", seconds_ago=1):
    ClusterLease.objects.filter(name=name).update(
        expires_at=timezone.now() - timedelta(seconds=seconds_ago)
    )


def test_first_machine_takes_the_lease_and_renews_it():
    assert cluster.try_acquire("primary", "A", 30, 10)
    assert cluster.try_acquire("primary", "A", 30, 10)  # renew
    assert not cluster.try_acquire("primary", "B", 30, 10)
    assert cluster.holds("primary", "A") and not cluster.holds("primary", "B")


def test_other_machine_waits_for_the_grace_period_after_expiry():
    cluster.try_acquire("primary", "A", 30, 10)
    _expire(seconds_ago=3)
    assert not cluster.holds("primary", "A")  # A already stops acting
    assert not cluster.try_acquire("primary", "B", 30, 10)  # but B still waits
    _expire(seconds_ago=11)
    assert cluster.try_acquire("primary", "B", 30, 10)
    assert not cluster.try_acquire("primary", "A", 30, 10)  # A cannot snatch it back
    assert ClusterLease.objects.get(name="primary").holder == "B"


def test_release_lets_the_other_machine_in_at_once():
    cluster.try_acquire("primary", "A", 30, 10)
    assert cluster.release("primary", "A")
    assert cluster.try_acquire("primary", "B", 30, 10)
    assert not cluster.release("primary", "A")


def test_is_leader_is_always_true_when_clustering_is_off():
    assert cluster.is_leader()
    assert not ClusterLease.objects.exists()


def test_is_leader_follows_the_lease_when_on():
    with ON:
        assert not cluster.is_leader()
        cluster.try_acquire("primary", "SONNGUYEN", 30)
        assert cluster.is_leader()
        assert cluster.current_leader()["holder"] == "SONNGUYEN"
        _expire()
        assert not cluster.is_leader()


def test_is_leader_is_false_when_the_database_fails(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(cluster, "holds", boom)
    with ON:
        assert cluster.is_leader() is False


def test_current_leader_without_a_lease():
    assert cluster.current_leader() == {"holder": "", "seconds_left": 0}


def test_claim_once():
    assert cluster.claim_once("x")  # clustering off: always allowed
    assert cluster.claim_once("x")
    with ON:
        assert cluster.claim_once("send:1:0")
        assert not cluster.claim_once("send:1:0")
        assert cluster.claim_once("send:1:1")
        _expire("once:send:1:0")
        assert cluster.purge_expired_claims() == 1


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make_guard(tmp_path, **kw):
    clock = Clock()
    seen = {"v": "none"}
    restored = []
    opts = dict(
        node="PC-02",
        preferred=False,
        failover_after=300,
        self_demote_after=120,
        ttl=30,
        public_url="https://x/cluster/status/",
        backup_dir=str(tmp_path),
        state_dir=str(tmp_path / "state"),
        probe=lambda url, node: seen["v"],
        healthy=lambda url: True,
        restore=lambda b, d, t: restored.append(b.path.name) or True,
        has_data=lambda: True,
        clock=clock,
    )
    opts.update(kw)
    return Guard(**opts), clock, seen, restored


def test_standby_takes_over_only_after_the_site_is_down_long_enough(tmp_path, monkeypatch):
    promoted = []
    monkeypatch.setattr(
        "common.management.commands.cluster_guard.on_promoted", lambda: promoted.append(1)
    )
    (tmp_path / "zalo_ai_SONNGUYEN_20261203_070000.sql.gz").write_bytes(b"x")
    (tmp_path / "zalo_ai_SONNGUYEN_20261203_071000.sql.gz").write_bytes(b"x")
    g, clock, seen, restored = make_guard(tmp_path)
    with ON:
        assert not g.step()
        clock.t += 200
        assert not g.step()
        seen["v"] = "error"  # our own internet blipped: the wait starts over
        assert not g.step()
        seen["v"] = "none"
        assert not g.step()
        clock.t += 299
        assert not g.step()
        clock.t += 1
        assert g.step()
    assert restored == ["zalo_ai_SONNGUYEN_20261203_071000.sql.gz"]
    assert promoted == [1]
    assert cluster.holds("primary", "PC-02")
    assert AuditLog.objects.filter(action="cluster.restored").exists()


def test_standby_never_takes_over_while_the_other_machine_serves(tmp_path):
    g, clock, seen, _ = make_guard(tmp_path)
    seen["v"] = "other"
    for _ in range(5):
        clock.t += 1000
        assert not g.step()


def test_failed_restore_means_no_takeover(tmp_path):
    (tmp_path / "zalo_ai_SONNGUYEN_20261203_071000.sql.gz").write_bytes(b"x")
    g, clock, seen, _ = make_guard(tmp_path, restore=lambda b, d, t: False, failover_after=0)
    assert not g.step()
    assert not cluster.holds("primary", "PC-02")


def test_empty_standby_without_backup_refuses_to_take_over(tmp_path):
    g, *_ = make_guard(tmp_path, has_data=lambda: False, failover_after=0)
    assert not g.step()
    main, *_ = make_guard(
        tmp_path, node="SONNGUYEN", preferred=True, failover_after=0, has_data=lambda: False
    )
    assert main.step()  # the main machine serves its own database


def test_active_machine_steps_down(tmp_path, monkeypatch):
    monkeypatch.setattr("common.management.commands.cluster_guard.on_promoted", lambda: None)
    health = {"ok": True}
    g, clock, seen, _ = make_guard(tmp_path, failover_after=0, healthy=lambda url: health["ok"])
    assert g.step()
    seen["v"] = "self"
    assert g.step()
    seen["v"] = "error"  # our internet is down: keep going for a while, then step down
    assert g.step()
    clock.t += 119
    assert g.step()
    clock.t += 1
    assert not g.step()
    assert not cluster.holds("primary", "PC-02")
    assert AuditLog.objects.filter(action="cluster.demoted").exists()
    # split: the other machine answers too -> step down at once
    seen["v"] = "none"
    assert g.step()
    seen["v"] = "other"
    assert not g.step()
    # local web broken -> step down
    seen["v"] = "none"
    assert g.step()
    health["ok"] = False
    assert not g.step()


def test_operator_release_is_noticed(tmp_path, monkeypatch):
    monkeypatch.setattr("common.management.commands.cluster_guard.on_promoted", lambda: None)
    g, clock, seen, _ = make_guard(tmp_path, failover_after=0)
    assert g.step()
    seen["v"] = "self"
    cluster.release("primary", "PC-02")  # cluster_guard --standby from another process
    assert not g.step()


def test_guard_resumes_as_active_after_restart(tmp_path):
    cluster.try_acquire("primary", "PC-02", 30)
    g, *_ = make_guard(tmp_path)
    g.resume_state()
    assert g.leader


def test_guard_steps_down_on_local_database_error(tmp_path, monkeypatch):
    g, clock, seen, _ = make_guard(tmp_path)
    g.leader = True
    seen["v"] = "self"

    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(cluster, "holds", boom)
    assert g.step() is False


def test_pick_restore_rules(tmp_path):
    from common.management.commands.cluster_guard import list_backups, pick_restore

    for name in [
        "zalo_ai_20261201_020000.sql.gz",  # before two-machine mode (main machine)
        "zalo_ai_PC-02_20261202_100000.sql.gz",
        "pre_restore_PC-02_20261202_090000.sql.gz",  # never picked
        ".zalo_ai_SONNGUYEN_20261203_000000.partial",  # half-written: never picked
        "notes.txt",
    ]:
        (tmp_path / name).write_bytes(b"x")
    backups = list_backups(str(tmp_path))
    assert [b.node for b in backups] == ["", "PC-02"]
    assert pick_restore(backups, "PC-02", False) is None  # own backup is the newest
    assert pick_restore(backups, "SONNGUYEN", True).node == "PC-02"  # switch back
    (tmp_path / "zalo_ai_SONNGUYEN_20261203_080000.sql.gz").write_bytes(b"x")
    backups = list_backups(str(tmp_path))
    assert pick_restore(backups, "PC-02", False).node == "SONNGUYEN"
    assert pick_restore(backups, "SONNGUYEN", True) is None
    assert list_backups(str(tmp_path / "missing")) == []


def test_request_restore_round_trip(tmp_path):
    from common.management.commands.cluster_guard import Backup, request_restore

    backup = Backup(tmp_path / "zalo_ai_A_20261203_080000.sql.gz", "A", "20261203_080000")
    state = tmp_path / "state"

    def agent(_seconds):  # what backup_loop.sh does
        assert (state / "restore-request").read_text() == backup.path.name
        (state / "restore-done").write_text(backup.path.name + "\n")

    assert request_restore(backup, str(state), timeout=5, sleep=agent)

    def fails(_seconds):
        (state / "restore-failed").write_text("ERROR: boom")

    assert not request_restore(backup, str(state), timeout=5, sleep=fails)
    assert not request_restore(backup, str(state), timeout=0)


def test_probe_public_classifies_answers(monkeypatch):
    import io
    import urllib.error

    from common.management.commands import cluster_guard

    answers = {}

    def fake_urlopen(request, timeout):
        a = answers["v"]
        if isinstance(a, Exception):
            raise a
        return io.BytesIO(a)

    monkeypatch.setattr(cluster_guard.urllib.request, "urlopen", fake_urlopen)
    probe = cluster_guard.probe_public
    answers["v"] = b'{"node": "PC-02", "leader": true}'
    assert probe("https://x/", "PC-02") == "self"
    assert probe("https://x/", "SONNGUYEN") == "other"
    answers["v"] = b"{}"
    assert probe("https://x/", "PC-02") == "error"
    answers["v"] = urllib.error.HTTPError("u", 530, "x", {}, None)
    assert probe("https://x/", "PC-02") == "none"
    answers["v"] = urllib.error.HTTPError("u", 502, "x", {}, None)
    assert probe("https://x/", "PC-02") == "error"
    answers["v"] = OSError("no internet")
    assert probe("https://x/", "PC-02") == "error"


def test_on_promoted_requeues_and_restores(monkeypatch):
    from common.management.commands import cluster_guard

    calls = []
    monkeypatch.setattr(
        "apps.ai_engine.recovery.requeue_stalled_replies", lambda: calls.append("requeue") or 2
    )
    monkeypatch.setattr(
        "apps.channels.providers.personal_unofficial.tasks.ensure_personal_sessions.apply_async",
        lambda **kw: calls.append(("keep", kw)),
    )
    with override_settings(ZALO_PERSONAL_UNOFFICIAL_ENABLED=True):
        cluster_guard.on_promoted()
    assert calls == ["requeue", ("keep", {"countdown": 10})]


def test_local_web_healthy():
    assert local_web_healthy("")
    assert not local_web_healthy("http://127.0.0.1:1/healthz/", timeout=0.5)


def test_guard_command_once_and_standby(monkeypatch):
    from django.core.management import call_command

    from common.management.commands import cluster_guard

    call_command("cluster_guard", "--once")  # off: returns at once
    monkeypatch.setattr(cluster_guard, "probe_public", lambda url, node, timeout=8: "error")
    with ON, override_settings(CLUSTER_HEALTH_URL=""):
        call_command("cluster_guard", "--once")
        cluster.try_acquire("primary", "SONNGUYEN", 30)
        call_command("cluster_guard", "--standby")
        assert not cluster.is_leader()


class FakeChild:
    def __init__(self, cmd):
        self.cmd = cmd
        self.code = None
        self.signals = []

    def poll(self):
        return self.code

    def send_signal(self, sig):
        self.signals.append(sig)

    def wait(self, timeout=None):
        if self.code is None and timeout is not None:
            raise subprocess.TimeoutExpired(self.cmd, timeout)
        return self.code

    def kill(self):
        self.code = -9


def test_runner_starts_stops_and_restarts_with_leadership():
    leader = {"v": False}
    children = []

    def popen(cmd):
        children.append(FakeChild(cmd))
        return children[-1]

    r = Runner(["celery", "worker"], stop_timeout=0, popen=popen, is_leader=lambda: leader["v"])
    r.step()
    assert children == []
    leader["v"] = True
    r.step()
    assert len(children) == 1 and r.running()
    children[0].code = 1  # crashed while leader: restarted
    r.step()
    assert len(children) == 2
    leader["v"] = False
    r.step()
    assert children[1].signals and children[1].code == -9 and not r.running()


def test_run_when_leader_needs_a_command():
    from django.core.management import CommandError, call_command

    with pytest.raises(CommandError):
        call_command("run_when_leader", "--")


def test_cluster_status_page(client):
    body = client.get("/cluster/status/").json()
    assert body == {"cluster": False, "node": body["node"], "leader": True}
    with ON:
        response = client.get("/cluster/status/")
        assert response.json()["leader"] is False
        assert response["X-Cluster-Leader"] == "no"
        cluster.try_acquire("primary", "SONNGUYEN", 30)
        response = client.get("/cluster/status/")
        assert response.json()["active_node"] == "SONNGUYEN"
        assert response["X-Cluster-Leader"] == "yes"
