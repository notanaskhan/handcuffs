"""A pseudo-terminal (os.openpty, offline) standing in for the user's terminal in the F043 prompter tests."""

import asyncio
import contextlib
import os
import termios
from collections.abc import Callable
from dataclasses import dataclass, field

from hc.session.confirm import ConfirmQueue
from hc.session.confirm_render import PROMPT
from hc.session.confirm_terminal import DWELL_S, TTY_FLAGS, TerminalPrompter
from unit.session.support import FakeAsyncClock, wait_until


@dataclass
class Pty:
    master: int
    slave: int
    clock: FakeAsyncClock = field(default_factory=FakeAsyncClock)
    screen: bytearray = field(default_factory=bytearray)
    opened: list[int] = field(default_factory=list)

    def opener(self) -> int:
        """The prompter's /dev/tty, here the pty's slave device, opened the way the real one is."""
        fd = os.open(os.ttyname(self.slave), TTY_FLAGS)
        self.opened.append(fd)
        return fd

    def prompter(self, foreground: Callable[[int], bool] = lambda fd: True) -> TerminalPrompter:
        return TerminalPrompter(
            clock=self.clock, opener=self.opener, stdin_fd=self.slave, foreground=foreground, same=same_device
        )

    def queue(self) -> ConfirmQueue:
        return ConfirmQueue(self.prompter(), clock=self.clock)

    def text(self) -> str:
        return self.screen.decode("utf-8", "replace")

    def prompts(self) -> int:
        return self.text().count(PROMPT)

    def type(self, data: bytes) -> None:
        os.write(self.master, data)

    def close_master(self) -> None:
        asyncio.get_running_loop().remove_reader(self.master)
        os.close(self.master)
        self.master = -1

    def set_mode(self, *, canonical: bool = True, icrnl: bool = False) -> None:
        attrs = termios.tcgetattr(self.slave)
        # CR stays CR (F043: `y\r` is testable) unless icrnl (F044: a heads-up needs ICRNL, the usual default)
        attrs[0] = attrs[0] | termios.ICRNL if icrnl else attrs[0] & ~termios.ICRNL
        attrs[3] &= ~termios.ECHO
        attrs[3] = attrs[3] | termios.ICANON if canonical else attrs[3] & ~termios.ICANON
        termios.tcsetattr(self.slave, termios.TCSANOW, attrs)

    async def shown(self, n: int = 1) -> None:
        """Wait for prompt n, let the dwell pass, and return once the answer is being read."""
        await wait_until(lambda: self.prompts() == n and self.clock.sleepers == 2)
        self.clock.advance(DWELL_S)
        await wait_until(lambda: self.clock.sleepers == 1)


def same_device(stdin_fd: int, fd: int) -> bool:
    """Stands in for `same_terminal` here, where the pty is not the test's controlling terminal (so the real
    check always says no) and `opener` opens the slave by name, so its st_rdev is the slave's. The real check
    runs on a controlling pty in test_confirm_terminal_real_tty."""
    return os.fstat(stdin_fd).st_rdev == os.fstat(fd).st_rdev


def open_pty() -> Pty:
    master, slave = os.openpty()
    p = Pty(master, slave)
    p.set_mode()

    def drain() -> None:
        with contextlib.suppress(BlockingIOError):
            try:
                p.screen.extend(os.read(p.master, 65536))
            except OSError:
                asyncio.get_running_loop().remove_reader(p.master)

    asyncio.get_running_loop().add_reader(master, drain)
    return p


def close_pty(p: Pty) -> list[str]:
    """Close everything; return leaks found (a reader left on a prompter fd, or a prompter fd left open)."""
    loop = asyncio.get_running_loop()
    leaks = [f"reader on {fd}" for fd in p.opened if loop.remove_reader(fd)]
    device = os.fstat(p.slave).st_rdev
    for fd in sorted(set(p.opened)):
        try:
            still_ours = os.fstat(fd).st_rdev == device  # a reused number that points elsewhere is no leak
        except OSError:
            continue
        if still_ours:
            leaks.append(f"fd {fd} open")
            os.close(fd)
    if p.master >= 0:
        loop.remove_reader(p.master)
    for fd in (p.master, p.slave):
        if fd >= 0:
            with contextlib.suppress(OSError):
                os.close(fd)
    return leaks
