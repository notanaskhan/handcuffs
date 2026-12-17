"""The production TerminalPrompter on a real controlling terminal (batch B bug, ADR 0046).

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
from dataclasses import dataclass
from pathlib import Path

import pytest

from hc.session.confirm import Approved, Cancelled, CancelReason
from hc.session.confirm_terminal import open_tty, same_terminal

ROOT = Path(__file__).resolve().parents[3]
CHILD = Path(__file__).with_name("tty_child.py")
POLLS = 200  # x 0.1 s select timeouts: a hang guard only, never a budget (no clock is read)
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
        child.wait()
        os.close(master)
        os.close(ctl_read)


def _talk(master: int, ctl: int, answer: bytes) -> Outcome:
    screen, lines, pending = bytearray(), [], b""
    asked = False
    with selectors.DefaultSelector() as sel:
        sel.register(master, selectors.EVENT_READ)
        sel.register(ctl, selectors.EVENT_READ)
        for _ in range(POLLS):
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
    assert (out.result, out.asked) == (repr((b"y\n", [True])), True), out.screen
    assert b"heads-up card" in out.screen


@pytest.mark.parametrize("mode", ["other_pty", "pipe", "background", "no_ctty"])
def test_a_card_without_stdin_on_our_foreground_terminal_cancels_unshown(mode: str) -> None:
    out = run_child(mode)
    assert (out.result, out.asked) == (OTHER, False), out.screen
    assert b"Approve?" not in out.screen


def test_the_card_opens_the_device_stdin_names_never_dev_tty() -> None:
    master, slave = os.openpty()
    read, write = os.pipe()
    try:
        fd = open_tty(slave)
        try:
            assert os.fstat(fd).st_rdev == os.fstat(slave).st_rdev  # /dev/tty would be major 2, minor 0
            assert os.get_blocking(fd) is False
        finally:
            os.close(fd)
        with pytest.raises(OSError):
            open_tty(read)  # a pipe names no terminal
    finally:
        for x in (master, slave, read, write):
            os.close(x)


def test_a_terminal_that_is_not_our_controlling_one_is_never_the_same_terminal() -> None:
    master, slave = os.openpty()  # not this process's controlling terminal: tcgetpgrp says ENOTTY
    read, write = os.pipe()
    try:
        fd = open_tty(slave)
        try:
            assert same_terminal(slave, fd) is False
            assert same_terminal(read, fd) is False
        finally:
            os.close(fd)
    finally:
        for x in (master, slave, read, write):
            os.close(x)
