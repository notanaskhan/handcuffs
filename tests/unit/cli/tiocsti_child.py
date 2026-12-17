"""Child process for test_child_tiocsti_real_tty: hc on a real controlling terminal spawns a client the way
hc does (`spawn.start_client` + `spawn.spawn_client`, the production spawner), and the client tries to push
`y⏎` into that terminal with TIOCSTI, as a Live confirm card's answer.

Run as `python tiocsti_child.py SLAVE_FD CTL_FD INJECTOR MODE`. MODE:
- `run`: `hc run`'s shape. os.login_tty makes the pty slave our controlling terminal (setsid, TIOCSCTTY,
  slave on fds 0-2), then the client is spawned with no app stop line.
- `app_tree`: an app tree's shape (ADR 0032). setsid() with no controlling terminal (the app spawns the brain
  with POSIX_SPAWN_SETSID), the slave on fds 0-2 anyway, then the client is spawned with an app stop line
  (it stays in our session and process group).
- `app_tree_ctty`: the app tree's spawn while we do have a controlling terminal. A control: it shows that a
  child left in our session can inject, so the test can tell the hole from the fix.
The injector's exit status is 0 if both bytes went in, else the errno. Then we read our stdin (non-blocking)
for what arrived. `= (status, bytes)` goes back over CTL_FD as one line. Offline: a local pseudo-terminal.
"""

import os
import sys
from pathlib import Path

from hc.cli import spawn

TOKEN = "ab" * 32


def setup(slave: int, mode: str) -> int | None:
    """Our terminal setup; the app stop line's read end for the app-tree modes."""
    if mode == "app_tree":
        os.setsid()
        for fd in (0, 1, 2):
            os.dup2(slave, fd)
    else:
        os.login_tty(slave)
    if mode == "run":
        return None
    stop_read, _ = os.pipe()  # the write end stays open: the line never fires here
    return stop_read


def main() -> None:
    slave, ctl, injector, mode = int(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
    try:
        stop = setup(slave, mode)
        child = spawn.start_client(injector, TOKEN, Path("/nonexistent/brain.sock"), spawn.spawn_client,
                                   {}, app_stop_fd=stop)  # fmt: skip
        status = child.wait(timeout=20)  # type: ignore[attr-defined]
        os.set_blocking(0, False)
        try:
            arrived = os.read(0, 64)
        except BlockingIOError:
            arrived = b""
        os.write(ctl, f"= {(status, arrived)!r}\n".encode())
    except BaseException as err:  # the parent shows this instead of hanging
        os.write(ctl, f"! {err!r}\n".encode())
        os._exit(1)
    os._exit(0)


if __name__ == "__main__":
    main()
