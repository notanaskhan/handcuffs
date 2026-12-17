"""The production TerminalPrompter on a real controlling terminal (batch B bug, ADR 0045+).

Every other prompter test runs in-process on a pty that isn't the test's controlling terminal, with the
terminal checks faked. These run tty_child.py in a child process whose controlling terminal is a fresh pty,
with every check real: the /dev/tty opener, stdin, foreground, same terminal. On macOS an fd opened from
/dev/tty reports the generic /dev/tty device (st_rdev major 2, minor 0), never the pty's, so a check that
compares st_rdev with stdin's cancels every card. Offline: a local pseudo-terminal; nothing is posted.
"""

import os
import selectors
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from hc.session.confirm import Approved, Cancelled, CancelReason

ROOT = Path(__file__).resolve().parents[3]
CHILD = Path(__file__).with_name("tty_child.py")
DEADLINE_S = 20.0  # a hang guard only, never a budget
APPROVED = repr(Approved(action_id="act_1", decision_id="dec_1"))
OTHER = repr(Cancelled(CancelReason.OTHER))


@dataclass
class Outcome:
    result: str  # the child's `= repr` line, or `! error`
    asked: bool  # the child reached the answer read and was sent the answer
    screen: bytes


def run_child(mode: str, answer: bytes = b"y\n") -> Outcome:
    master, slave = os.openpty()
    ctl_read, ctl_write = os.pipe()
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "brain"), str(ROOT / "tests")])}
    try:
        child = subprocess.Popen(
            [sys.executable, str(CHILD), str(slave), str(ctl_write), mode],
            pass_fds=(slave, ctl_write),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )
    finally:
        os.close(slave)
        os.close(ctl_write)
    try:
        return _talk(master, ctl_read, answer)
    finally:
        child.kill()
        child.wait(DEADLINE_S)
        os.close(master)
        os.close(ctl_read)


def _talk(master: int, ctl: int, answer: bytes) -> Outcome:
    screen, lines, pending = bytearray(), [], b""
    asked = False
    with selectors.DefaultSelector() as sel:
        sel.register(master, selectors.EVENT_READ)
        sel.register(ctl, selectors.EVENT_READ)
        end = time.monotonic() + DEADLINE_S
        while time.monotonic() < end:
            for key, _ in sel.select(0.1):
                try:
                    data = os.read(key.fd, 65536)
                except OSError:  # EIO: the child closed the terminal
                    data = b""
                if not data:
                    sel.unregister(key.fd)
                    continue
                if key.fd == master:
                    screen.extend(data)
                    continue
                pending += data
                *done, pending = pending.split(b"\n")
                lines.extend(line.decode() for line in done)
            for line in lines:
                if line == "R" and not asked:
                    asked = True
                    os.write(master, answer)
                elif line[:2] in ("= ", "! "):
                    return Outcome(line[2:] if line[0] == "=" else line, asked, bytes(screen))
            lines = [line for line in lines if line != "R"]
    return Outcome("! deadline", asked, bytes(screen))


def test_a_card_on_the_controlling_terminal_approves_with_y() -> None:
    out = run_child("card")
    assert (out.result, out.asked) == (APPROVED, True), out.screen
    assert b"Approve?" in out.screen


def test_a_heads_up_on_the_controlling_terminal_is_visible_and_takes_y() -> None:
    out = run_child("countdown")
    assert (out.result, out.asked) == (repr((b"y\n", True)), True), out.screen
    assert b"heads-up card" in out.screen


@pytest.mark.parametrize("mode", ["other_pty", "pipe", "background", "no_ctty"])
def test_a_card_without_stdin_on_our_foreground_terminal_cancels_unshown(mode: str) -> None:
    out = run_child(mode)
    assert (out.result, out.asked) == (OTHER, False), out.screen
    assert b"Approve?" not in out.screen
