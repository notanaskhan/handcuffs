"""Ctrl-C with the client in its own session (fix-child-session, ADR 0046 addendum).

`run_task` runs in a child Python process whose controlling terminal is a fresh pty (os.login_tty), with the
production spawner and a stub client (a tiny script run with this interpreter, never hc-client) that never
says hello. Ctrl-C is SIGINT to the terminal's foreground process group. The client leads its own session, so
it never gets that SIGINT: the brain's own teardown ends it (SIGTERM after no hello), `hc: interrupted.` exit
130, and no client is left. Offline: a fake provider, a local pty, nothing posted.
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
DRIVER = """
import asyncio, os, sys
from pathlib import Path
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Text
from hc.session.run_once import RunSettings

os.login_tty(int(sys.argv[3]))
cfg = RunConfig(run_dir=Path(sys.argv[1]), timing_dir=None, client=Path(sys.argv[2]),
                clock=FakeClock(), base_env={"HOME": "/Users/nobody"}, hello_timeout_s=60.0,
                host=lambda: frozenset({"com.apple.Terminal"}),
                settings=RunSettings(loop=False,
                                     provider=FakeProvider([Text('say "x"\\n')]), model="fake-model"))
sys.exit(asyncio.run(run_task(RunArgs("Add bread", "Notes"), cfg)))
"""
STUB = """
import os, signal, time
MARK = {mark!r}
def note(text):
    with open(MARK, "a") as out:
        out.write(text + "\\n")
signal.signal(signal.SIGINT, lambda *_: note("SIGINT"))
note(f"{{os.getpid()}} {{os.getsid(0)}}")
while True:
    time.sleep(1)
"""


@pytest.fixture
def stub(tmp_path: Path) -> tuple[Path, Path]:
    mark = tmp_path / "mark.txt"
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text(f"#!{sys.executable}\n{STUB.format(mark=str(mark))}")
    path.chmod(0o755)
    return path, mark


def _wait(predicate: object, what: str, master: int, screen: bytearray, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():  # type: ignore[operator]
        assert time.monotonic() < deadline, (what, bytes(screen))
        try:
            screen.extend(os.read(master, 4096))
        except BlockingIOError:
            time.sleep(0.02)
        except OSError:
            time.sleep(0.02)


@pytest.mark.timing  # real processes, waited on with bounded timeouts
def test_ctrl_c_reaches_the_brain_only_and_the_brain_ends_the_client(
    short_tmp: Path, stub: tuple[Path, Path]
) -> None:
    client, mark = stub
    master, slave = os.openpty()
    os.set_blocking(master, False)
    env = {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/"),
           "PYTHONPATH": os.pathsep.join([str(ROOT / "brain"), str(ROOT / "tests")])}  # fmt: skip
    proc = subprocess.Popen([sys.executable, "-c", DRIVER, str(short_tmp / "run"), str(client), str(slave)],
                            env=env, pass_fds=(slave,), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)  # fmt: skip
    screen = bytearray()
    try:
        _wait(lambda: mark.exists() and mark.read_text().endswith("\n"), "client up", master, screen)
        pid, sid = (int(x) for x in mark.read_text().split()[:2])
        assert sid == pid != proc.pid  # the client leads its own session, not the brain's
        os.killpg(proc.pid, signal.SIGINT)  # Ctrl-C: the terminal's foreground group is the brain's
        _wait(lambda: proc.poll() is not None, "brain exit", master, screen)
        _wait(lambda: b"hc: interrupted." in screen, "interrupted line", master, screen, 5.0)
        assert proc.returncode == 130, bytes(screen)
        assert "SIGINT" not in mark.read_text()  # the client never saw the terminal's Ctrl-C
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)  # reaped by the brain: no client left behind
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        os.close(slave)
        os.close(master)
