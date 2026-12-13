"""deploy/scripts/backup_loop.sh: a failed pg_dump never counts as a backup and never prunes
a good older file (incident 13/12/2026: 13 of 14 backups were 20-byte empty files)."""

import gzip
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from django.conf import settings

SCRIPT = Path(settings.BASE_DIR) / "deploy" / "scripts" / "backup_loop.sh"
SH = shutil.which("sh")
pytestmark = pytest.mark.skipif(SH is None, reason="needs a POSIX shell")

GOOD_DUMP = (
    "-- PostgreSQL database dump\nCREATE TABLE t ();\n-- PostgreSQL database dump complete\n"
)


def _tool(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(0o755)


def _run(tmp_path: Path, *, dump_ok: bool, ready: bool = True, keep: int = 2):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    backups = tmp_path / "backups"
    backups.mkdir(exist_ok=True)
    if dump_ok:
        (tmp_path / "dump.sql").write_text(GOOD_DUMP)
        _tool(bin_dir, "pg_dump", f'cat "{tmp_path / "dump.sql"}"')
    else:
        _tool(bin_dir, "pg_dump", 'echo "connection refused" >&2; exit 1')
    _tool(bin_dir, "pg_isready", "exit 0" if ready else "exit 2")
    _tool(bin_dir, "psql", "exit 0")
    _tool(bin_dir, "sleep", "exit 0")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "BACKUP_ROOT": str(backups),
        "BACKUP_KEEP": str(keep),
        "BACKUP_WAIT_SECONDS": "4",
        "CLUSTER_STATE_DIR": str(tmp_path / "cluster"),
    }
    result = subprocess.run(  # noqa: S603 - the repo's own script, fixed arguments
        [SH, str(SCRIPT), "once"], env=env, capture_output=True, text=True, timeout=30
    )
    return result, backups


def _old_backups(backups: Path, count: int) -> list[Path]:
    files = []
    for i in range(count):
        path = backups / f"zalo_ai_2026120{i + 1}_000000.sql.gz"
        path.write_bytes(gzip.compress(GOOD_DUMP.encode()))
        os.utime(path, (1_000_000 + i, 1_000_000 + i))
        files.append(path)
    return files


def test_good_dump_is_kept_and_old_ones_pruned(tmp_path):
    (tmp_path / "backups").mkdir()
    old = _old_backups(tmp_path / "backups", 2)
    result, backups = _run(tmp_path, dump_ok=True, keep=2)
    assert result.returncode == 0, result.stdout + result.stderr
    files = sorted(p.name for p in backups.glob("zalo_ai_*.sql.gz"))
    assert len(files) == 2 and old[0].name not in files
    newest = max(backups.glob("zalo_ai_*.sql.gz"), key=lambda p: p.stat().st_mtime)
    assert "dump complete" in gzip.decompress(newest.read_bytes()).decode()


def test_failed_dump_writes_nothing_and_prunes_nothing(tmp_path):
    (tmp_path / "backups").mkdir()
    old = _old_backups(tmp_path / "backups", 2)
    result, backups = _run(tmp_path, dump_ok=False, keep=2)
    assert result.returncode == 1 and "pg_dump failed" in result.stdout
    assert sorted(backups.iterdir()) == sorted(old)


def test_database_not_ready_takes_no_backup(tmp_path):
    result, backups = _run(tmp_path, dump_ok=True, ready=False)
    assert result.returncode == 1 and "not ready" in result.stdout
    assert not list(backups.glob("*.sql.gz"))
