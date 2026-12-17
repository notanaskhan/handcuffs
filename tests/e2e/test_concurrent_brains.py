"""Batch A bug (blocks F029): two `hc observe` started at the same moment. The race is forced with a seam:
the second brain (a real subprocess running `run_observe` on the same run dir, with a fake client) starts
while the first sits between its stale-socket check and its bind. Exactly one wins: the loser exits 7 with
the fixed line and no traceback, the winner prints its table, exits 0 and cleans the run dir up afterwards."""

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from e2e.support import ROOT, TAG, FakeSpawner, golden, reply
from hc.cli import ObserveConfig, run_observe
from hc.core.clock import FakeClock
from hc.server import server
from hc.session import observe_text as text

SECOND = """
import asyncio, sys
from pathlib import Path
import offline_guard
offline_guard.install()
from e2e.support import TAG, FakeSpawner, reply
from hc.cli import ObserveConfig, run_observe
from hc.core.clock import FakeClock

cfg = ObserveConfig(run_dir=Path(sys.argv[1]), timing_dir=None, client=Path(sys.argv[2]),
                    spawn=FakeSpawner(reply("observation")), clock=FakeClock(), tag=TAG,
                    base_env={"HOME": "/Users/nobody"}, hello_timeout_s=2.0, reply_grace_s=1.0)
sys.exit(asyncio.run(run_observe("Notes", cfg)))
"""


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


def start_second(run_dir: Path, client: Path) -> subprocess.CompletedProcess[str]:
    env = {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/"),
           "PYTHONPATH": os.pathsep.join([str(ROOT / "brain"), str(ROOT / "tests")])}  # fmt: skip
    return subprocess.run([sys.executable, "-c", SECOND, str(run_dir), str(client)], env=env,
                          capture_output=True, text=True, timeout=60, check=False)  # fmt: skip


@pytest.mark.asyncio
async def test_two_brains_at_once_give_one_winner_and_one_exit_7(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = short_tmp / "run"
    real, seconds = server.clear_stale, []

    def check(path: Path) -> None:
        real(path)
        if not seconds:  # ours has checked and not bound yet: the second brain starts now
            seconds.append(start_second(run_dir, client_bin))

    monkeypatch.setattr(server, "clear_stale", check)
    spawner = FakeSpawner(reply("observation"))
    cfg = ObserveConfig(run_dir=run_dir, timing_dir=tmp_path / "logs", client=client_bin, spawn=spawner,
                        clock=FakeClock(), tag=TAG, base_env={"HOME": "/Users/nobody"}, stdout=io.StringIO(),
                        stderr=io.StringIO(), hello_timeout_s=2.0, reply_grace_s=1.0)  # fmt: skip
    code = await run_observe("Notes", cfg)

    assert len(seconds) == 1
    loser = seconds[0]
    assert (loser.returncode, loser.stdout, loser.stderr) == (7, "", text.BRAIN_RUNNING + "\n")
    assert "Traceback" not in loser.stderr
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    assert (code, out, err) == (0, golden("observation"), "")
    assert spawner.child.returncode is not None
    assert not run_dir.exists()
