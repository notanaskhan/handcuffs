"""F101 with `hc session` in a real subprocess (tests/e2e/app_session_wrapper.py; FakeSpawner, no real
client): the lifeline hard-exits a hung brain after the app goes away (M21); `hc run` beside a running tree is
refused with exit 7 and both fixed lines, and the tree is unaffected (Rev 2 R1c); under a pty that is its
controlling terminal nothing is written to the terminal, nothing is approved and /dev/tty is never opened
(Rev 2 R3)."""

import asyncio
import io
import json
import os
import pty
import select
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Text
from hc.session import observe_text
from hc.session.run_once import RunSettings

ROOT = Path(__file__).parents[2]


class Tree:
    """A wrapper subprocess with the app's two descriptors; the test is the app."""

    def __init__(self, mode: str, run_dir: Path, report: Path, tty: int | None = None) -> None:
        self.app, brain = socket.socketpair()
        stop_read, self.stop_write = os.pipe()
        env = {
            "HOME": str(run_dir.parent),
            "PATH": "/usr/bin:/bin",
            "HC_APP_FD": str(brain.fileno()),
            "HC_APP_STOP_FD": str(stop_read),
            "PYTHONPATH": f"{ROOT / 'brain'}:{ROOT / 'tests'}",
        }
        stdio: Any = subprocess.DEVNULL if tty is None else tty
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "e2e.app_session_wrapper", mode, str(run_dir), str(report)],
            env=env,
            cwd=ROOT,
            pass_fds=(brain.fileno(), stop_read),
            stdin=stdio,
            stdout=stdio,
            stderr=stdio,
            start_new_session=tty is not None,
        )
        brain.close()
        os.close(stop_read)
        self.buffer = b""

    def recv(self, timeout: float = 30.0) -> dict[str, Any]:
        while b"\n" not in self.buffer:
            ready, _, _ = select.select([self.app], [], [], timeout)
            assert ready, "no app-channel message"
            data = self.app.recv(65536)
            assert data, "the tree closed the channel"
            self.buffer += data
        line, self.buffer = self.buffer.split(b"\n", 1)
        return json.loads(line)  # type: ignore[no-any-return]

    def until(self, kind: str, **match: Any) -> dict[str, Any]:
        while True:
            message = self.recv()
            if message["type"] == kind and all(message["body"].get(k) == v for k, v in match.items()):
                return message

    def send(self, kind: str, **body: Any) -> None:
        if kind == "task":  # app channel v1.1 (F180): a fresh app-minted id per task
            self.tasks = getattr(self, "tasks", 0) + 1
            body.setdefault("id", f"tsk_{self.tasks:016d}")
        self.app.sendall((json.dumps({"v": 1, "type": kind, "body": body}) + "\n").encode())

    def close(self) -> None:
        self.app.close()
        os.close(self.stop_write)
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)


@pytest.mark.timing
def test_the_lifeline_hard_exits_a_hung_brain_when_the_app_goes_away(short_tmp: Path) -> None:
    tree = Tree("hang", short_tmp / "run", short_tmp / "report.json")
    try:
        tree.until("state", phase="ready")
        tree.app.shutdown(socket.SHUT_RDWR)  # the app crashed; the loop is blocked, only the thread runs
        assert tree.proc.wait(timeout=15) == 3  # EXIT_LIFELINE, from the reader thread's timer
    finally:
        tree.close()


@pytest.mark.timing
def test_hc_run_beside_a_running_tree_is_refused_with_exit_7(short_tmp: Path, tmp_path: Path) -> None:
    run_dir = short_tmp / "run"
    tree = Tree("plain", run_dir, short_tmp / "report.json")
    try:
        tree.until("state", phase="ready")
        out, err = io.StringIO(), io.StringIO()
        cfg = RunConfig(
            run_dir=run_dir,
            timing_dir=None,
            client=Path("/usr/bin/true"),
            clock=FakeClock(),
            base_env={"HOME": "/Users/nobody"},
            stdout=out,
            stderr=err,
            hello_timeout_s=2.0,
            host=lambda: frozenset({"com.apple.Terminal"}),
            language=lambda: "en",
            settings=RunSettings(provider=FakeProvider([Text('say "x"\n')]), model="m"),
        )
        code = asyncio.run(run_task(RunArgs("Add bread", "Notes"), cfg))
        assert code == 7
        assert observe_text.BRAIN_RUNNING in err.getvalue() and observe_text.APP_MAY_HOLD in err.getvalue()
        tree.send("bye")  # the tree is unaffected: it still answers and ends normally
        assert tree.until("ended")["body"] == {"reason": "quit"}
        assert tree.proc.wait(timeout=15) == 0
    finally:
        tree.close()


@pytest.mark.timing
def test_under_a_controlling_pty_nothing_reaches_the_terminal_and_nothing_is_approved(
    short_tmp: Path,
) -> None:
    master, slave = pty.openpty()
    report = short_tmp / "report.json"
    tree = Tree("pty", short_tmp / "run", report, tty=slave)
    os.close(slave)
    try:
        tree.until("state", phase="ready")
        for text in ("press it", "erase it"):
            tree.send("task", text=text, app="com.apple.Notes")
            tree.until("state", phase="working")
            tree.until("state", phase="ready")
        tree.send("bye")
        tree.until("ended")
        assert tree.proc.wait(timeout=15) == 0
        written = b""
        while select.select([master], [], [], 0.2)[0]:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            written += chunk
        assert written == b""  # no phrase prompt, no confirmation card, no run text on the terminal
        result = json.loads(report.read_text())
        assert result["tty_ok"] is True  # the brain really had a controlling terminal
        assert result["confirmed"] == 0 and result["tty_opens"] == 0
    finally:
        tree.close()
        os.close(master)
