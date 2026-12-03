"""Run a command only while this machine is the active one (two-machine mode).

    python manage.py run_when_leader -- celery -A config worker --loglevel=info

Starts the command when this machine holds the leader lease, stops it (SIGTERM, then SIGKILL
after --stop-timeout seconds) as soon as it does not, and restarts it if it exits while this
machine is still the leader. With CLUSTER_ENABLED off it simply runs the command.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from common import cluster

logger = logging.getLogger("common.cluster")


class Runner:
    def __init__(self, cmd, *, stop_timeout=30.0, popen=subprocess.Popen, is_leader=None):
        self.cmd = cmd
        self.stop_timeout = stop_timeout
        self.popen = popen
        self.is_leader = is_leader or cluster.is_leader
        self.child = None

    def running(self) -> bool:
        return self.child is not None and self.child.poll() is None

    def step(self) -> None:
        leader = self.is_leader()
        if leader and not self.running():
            if self.child is not None:
                code = self.child.poll()
                logger.warning("cluster: %s exited (%s), restarting", self.cmd[0], code)
            logger.warning("cluster: active machine, starting %s", " ".join(self.cmd))
            self.child = self.popen(self.cmd)
        elif not leader and self.running():
            logger.warning("cluster: standby, stopping %s", self.cmd[0])
            self.stop()

    def stop(self) -> None:
        if not self.running():
            self.child = None
            return
        self.child.send_signal(signal.SIGTERM)
        try:
            self.child.wait(timeout=self.stop_timeout)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.wait()
        self.child = None


class Command(BaseCommand):
    help = "Run a command only while this machine is the active one (two-machine mode)."

    def add_arguments(self, parser):
        parser.add_argument("--poll", type=float, default=3.0)
        parser.add_argument("--stop-timeout", type=float, default=30.0)
        parser.add_argument("cmd", nargs="+")

    def handle(self, *args, cmd, poll, stop_timeout, **options):
        if cmd and cmd[0] == "--":
            cmd = cmd[1:]
        if not cmd:
            raise CommandError("give the command to run after --")
        if not cluster.enabled():
            os.execvp(cmd[0], cmd)  # noqa: S606 - one machine: behave exactly like the plain command
        runner = Runner(cmd, stop_timeout=stop_timeout)
        stopping = []
        signal.signal(signal.SIGTERM, lambda *_: stopping.append(True))
        signal.signal(signal.SIGINT, lambda *_: stopping.append(True))
        while not stopping:
            close_old_connections()
            runner.step()
            deadline = time.monotonic() + poll
            while not stopping and time.monotonic() < deadline:
                time.sleep(0.1)
        runner.stop()
