"""F036 e2e with a real pseudo-terminal and the real phrase reader (contract § 4 step 2): `run_task --live`
runs in a child Python process whose stdin and stderr are a pty. Ctrl-C (SIGINT) at the prompt exits 130 with
"hc: interrupted." and spawns nothing; a wrong phrase rehearses. Offline: a fake provider, a spawner that only
records, no real client."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hc.session import live_text

ROOT = Path(__file__).parents[2]
DRIVER = """
import asyncio, sys
from pathlib import Path
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Text
from hc.session.run_once import RunSettings

def spawn(*_):
    sys.stderr.write("SPAWNED\\n")
    sys.stderr.flush()
    raise OSError("no client in this test")

cfg = RunConfig(run_dir=Path(sys.argv[1]), timing_dir=None, client=Path(sys.argv[2]), spawn=spawn,
                clock=FakeClock(), base_env={"HOME": "/Users/nobody"}, hello_timeout_s=2.0,
                host=lambda: frozenset({"com.apple.Terminal"}),
                settings=RunSettings(loop=False,
                                     provider=FakeProvider([Text('say "x"\\n')]), model="fake-model"))
sys.exit(asyncio.run(run_task(RunArgs("Add bread", "Notes", live=True), cfg)))
"""


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


class Child:
    def __init__(self, run_dir: Path, client: Path) -> None:
        self.master, slave = os.openpty()
        env = {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/"),
               "PYTHONPATH": os.pathsep.join([str(ROOT / "brain"), str(ROOT / "tests")])}  # fmt: skip
        self.proc = subprocess.Popen([sys.executable, "-c", DRIVER, str(run_dir), str(client)], env=env,
                                     stdin=slave, stdout=slave, stderr=slave,
                                     start_new_session=True)  # fmt: skip
        # Keep our copy of the slave open until `finish`: on macOS, when the last slave fd closes, output the
        # master hasn't read yet is discarded, so a child that exits before we read would lose its tail.
        self.slave = slave
        self.screen = b""

    def read_until(self, needle: bytes, timeout: float = 20.0) -> None:
        deadline = time.monotonic() + timeout
        os.set_blocking(self.master, False)
        while needle not in self.screen:
            assert time.monotonic() < deadline, self.screen
            try:
                self.screen += os.read(self.master, 4096)
            except BlockingIOError:
                time.sleep(0.02)
            except OSError:  # the child closed the pty
                break

    def finish(self, timeout: float = 60.0) -> int:
        """Read everything the child writes until it has exited and the pty holds nothing more. Reading while
        it runs keeps it from blocking on a full pty; the bound only guards against a hang."""
        os.set_blocking(self.master, False)
        deadline = time.monotonic() + timeout
        while True:
            assert time.monotonic() < deadline, self.screen
            exited = self.proc.poll() is not None  # polled before the read: an empty read after it is the end
            try:
                chunk = os.read(self.master, 4096)
            except BlockingIOError:
                if exited:
                    break
                time.sleep(0.02)
                continue
            self.screen += chunk
        os.close(self.slave)
        os.close(self.master)
        return self.proc.returncode


def test_ctrl_c_at_the_real_prompt_exits_130_and_spawns_nothing(short_tmp: Path, client_bin: Path) -> None:
    child = Child(short_tmp / "run", client_bin)
    child.read_until(b"anything else rehearses")
    child.proc.send_signal(signal.SIGINT)  # what Ctrl-C at the terminal delivers
    child.read_until(b"hc: interrupted.")
    code = child.finish()
    text = child.screen.decode("utf-8", "replace")
    assert code == 130, text
    assert "hc: interrupted." in text and "SPAWNED" not in text


def test_a_wrong_phrase_at_the_real_prompt_rehearses(short_tmp: Path, client_bin: Path) -> None:
    child = Child(short_tmp / "run", client_bin)
    child.read_until(b"anything else rehearses")
    os.write(child.master, b"nope\n")
    child.read_until(live_text.LIVE_WRONG_PHRASE.encode())
    child.finish()
    text = child.screen.decode("utf-8", "replace")
    assert "Rehearsal: nothing is posted" in text
