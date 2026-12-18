"""Child process for test_confirm_terminal_real_tty: a confirm card on a real controlling terminal.

Run as `python tty_child.py SLAVE_FD CTL_FD MODE`. It makes the pty slave its controlling terminal
(os.login_tty: setsid, TIOCSCTTY, slave on fds 0-2), then builds the production `TerminalPrompter()`:
the real /dev/tty opener, stdin fd 0, the real foreground and same-terminal checks. Only the dwell clock is
a stand-in: its `sleep` returns at once and tells the parent "R" over CTL_FD on the next loop pass, which is
after the post-dwell flush and once the answer is being read (no wall-clock race). The result's repr goes
back over CTL_FD as one line. Offline: a local pseudo-terminal, nothing posted anywhere.

MODE: `card` (a must card through ConfirmQueue), `countdown` (a heads-up, prompter level, plus `visible()`
while it waits), `other_pty` (stdin is another pty), `pipe` (stdin is a pipe), `background` (our process
group isn't the terminal's foreground group), `no_ctty` (a new session without a controlling terminal).
"""

import asyncio
import os
import sys
import time
from collections.abc import Callable

from hc.session.confirm import ConfirmQueue
from hc.session.confirm_terminal import TerminalPrompter
from unit.session.support import request


class SignalClock:
    def __init__(self, ctl: int) -> None:
        self._ctl = ctl
        self.probe: Callable[[], object] = lambda: None
        self.seen: list[object] = []  # probe() at each signal: while the answer is being read

    async def sleep(self, seconds: float) -> None:
        asyncio.get_running_loop().call_soon(self._signal)

    def _signal(self) -> None:
        self.seen.append(self.probe())
        os.write(self._ctl, b"R\n")

    def monotonic(self) -> float:
        return time.monotonic()


async def run(mode: str, ctl: int) -> object:
    clock = SignalClock(ctl)
    prompter = TerminalPrompter(clock=clock)
    if mode != "countdown":
        return await ConfirmQueue(prompter).submit(request(1))
    clock.probe = prompter.visible
    answer = await prompter.countdown(lambda width: "heads-up card\n", lambda: None)
    return answer, clock.seen


def setup(slave: int, mode: str) -> None:
    if mode == "no_ctty":
        os.setsid()
        for fd in (0, 1, 2):
            os.dup2(slave, fd)
        return
    os.login_tty(slave)
    if mode == "other_pty":
        _, other = os.openpty()  # O_NOCTTY is moot: we already have a controlling terminal
        os.dup2(other, 0)
    elif mode == "pipe":
        read, _ = os.pipe()
        os.dup2(read, 0)
    elif mode == "background":
        pid = os.fork()  # single-threaded here: no asyncio loop yet
        if pid:
            _, status = os.waitpid(pid, 0)
            os._exit(os.waitstatus_to_exitcode(status))
        os.setpgid(0, 0)  # a new process group, not the terminal's foreground group


def main() -> None:
    slave, ctl, mode = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    try:
        setup(slave, mode)
        result = asyncio.run(run(mode, ctl))
        os.write(ctl, f"= {result!r}\n".encode())
    except BaseException as err:  # the parent shows this instead of hanging
        os.write(ctl, f"! {err!r}\n".encode())
        os._exit(1)
    os._exit(0)


if __name__ == "__main__":
    main()
