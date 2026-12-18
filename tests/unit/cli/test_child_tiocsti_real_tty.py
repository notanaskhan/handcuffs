"""A client hc spawns can't type into hc's terminal (fix-child-session, ADR 0046 addendum).

On macOS, TIOCSTI works for any process whose controlling terminal is the target, so a child left in hc's
session could push `y⏎` into the terminal a Live confirm card reads. These run tiocsti_child.py in a child
process whose controlling terminal is a fresh pty; it spawns an injector with the production spawner, and the
injector tries TIOCSTI on its inherited stderr (that same pty). Offline: a local pseudo-terminal, nothing
posted anywhere.
"""

import ast
import errno
import os
import selectors
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CHILD = Path(__file__).with_name("tiocsti_child.py")
POLLS = 300  # x 0.1 s select timeouts: a hang guard only
INJECTOR = """
import fcntl, os, termios
try:
    for byte in (b"y", b"\\n"):
        fcntl.ioctl(2, termios.TIOCSTI, byte)
except OSError as err:
    os._exit(err.errno)
os._exit(0)
"""


@pytest.fixture
def injector(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text(f"#!{sys.executable}\n{INJECTOR}")
    path.chmod(0o755)
    return path


def run_child(mode: str, injector: Path) -> tuple[int, bytes]:
    master, slave = os.openpty()
    ctl_read, ctl_write = os.pipe()
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "brain"), str(ROOT / "tests")])}
    try:
        child = subprocess.Popen(
            [sys.executable, str(CHILD), str(slave), str(ctl_write), str(injector), mode],
            pass_fds=(slave, ctl_write), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, env=env,
        )  # fmt: skip
    finally:
        os.close(slave)
        os.close(ctl_write)
    try:
        line = _result(master, ctl_read)
    finally:
        child.kill()
        child.wait()
        os.close(master)
        os.close(ctl_read)
    assert line.startswith("= "), line
    status, arrived = ast.literal_eval(line[2:])
    return status, arrived


def _result(master: int, ctl: int) -> str:
    pending = b""
    with selectors.DefaultSelector() as sel:
        sel.register(master, selectors.EVENT_READ)  # drained so echo never blocks the child
        sel.register(ctl, selectors.EVENT_READ)
        for _ in range(POLLS):
            for key, _ in sel.select(0.1):
                try:
                    data = os.read(key.fd, 65536)
                except OSError:  # EIO: the child closed the terminal
                    data = b""
                if not data:
                    sel.unregister(key.fd)
                elif key.fd == ctl:
                    pending += data
                    if b"\n" in pending:
                        return pending.split(b"\n", 1)[0].decode()
    return "! deadline"


def test_hc_runs_client_cant_type_into_its_terminal(injector: Path) -> None:
    status, arrived = run_child("run", injector)
    assert status in (errno.EACCES, errno.EPERM), status
    assert arrived == b""


def test_an_app_trees_client_has_no_terminal_to_type_into(injector: Path) -> None:
    status, arrived = run_child("app_tree", injector)
    assert status in (errno.EACCES, errno.EPERM), status
    assert arrived == b""


def test_control_a_child_left_in_the_terminals_session_can_type_into_it(injector: Path) -> None:
    """The hole this closes, shown on this machine: without a new session the injection lands."""
    status, arrived = run_child("app_tree_ctty", injector)
    assert (status, arrived) == (0, b"y\n")
