# 0046 — The confirm card's terminal: stdin's device, checked as our controlling terminal

**Status:** accepted (fix-confirm-tty, 2026-12-18; launch-blocking bug from live batch B)

**Context.**
- Live batch B: every Live confirm card (F138/F183) and heads-up countdown (F044) cancelled at once with
  `CancelReason.OTHER` ("declined: couldn't confirm safely"), `confirm` span `cancelled` in ~1 ms.
- `TerminalPrompter` opened `/dev/tty` and required `fstat(stdin).st_rdev == fstat(tty_fd).st_rdev`. On macOS
  (Darwin 27.2) an fd opened from `/dev/tty` reports the generic `/dev/tty` device (major 2, minor 0), never
  the pty behind it (`ttyname(fd) == "/dev/tty"`, stdin `16/2`), so the check failed in every Terminal.app or
  iTerm session. The tests hid it: their opener opened the pty slave by name.
- Fixing only the comparison is not enough. Asyncio waits for the answer with `loop.add_reader`, and on macOS
  kqueue rejects a `/dev/tty` fd (`kevent` → `EINVAL`, seen in the new real-pty test), so the read failed
  and the card cancelled with `OTHER` after it was shown.
- The check exists so the card is shown on, and the answer read from, the terminal that is stdin and our
  controlling terminal, in the foreground. stdin from a file, a pipe or another terminal must never approve
  (F043/F044/F138 security reviews).

**Decision.**
- `open_tty(stdin_fd)` opens `os.ttyname(stdin_fd)` (the real `/dev/ttysNNN`) with
  `O_RDWR | O_NONBLOCK | O_NOCTTY`. stdin that isn't a terminal raises, which means UNAVAILABLE.
- `same_terminal(stdin_fd, fd)` checks the opened fd itself, not the path it was opened by: the same
  `st_rdev` as stdin, and `os.tcgetpgrp` succeeds on both with the same answer. `tcgetpgrp` fails with
  `ENOTTY` on any fd that isn't the caller's controlling terminal (POSIX `tcgetpgrp`,
  https://pubs.opengroup.org/onlinepubs/9799919799/functions/tcgetpgrp.html; macOS `tcgetpgrp(3)`: "the
  underlying terminal device represented by fildes is not the controlling terminal"; Python 3.14
  `os.tcgetpgrp`, https://docs.python.org/3.14/library/os.html#os.tcgetpgrp). So a renamed or swapped
  device node can't pass.
- `is_foreground(fd)` is unchanged: our process group must be the terminal's foreground group.
- `same` is injectable like `foreground`. The in-process pty tests inject an `st_rdev` comparison, because
  their pty can't be the test process's controlling terminal. The production defaults run unfaked in
  `tests/unit/session/test_confirm_terminal_real_tty.py`. Those tests start `tty_child.py` in a child
  process whose controlling terminal is a fresh pty (`os.login_tty`). Only the dwell clock is a stand-in,
  and it tells the parent when the answer is being read, so there is no wall-clock race.
- Rejected: keeping `/dev/tty` and comparing process groups. The identity would hold, but kqueue still
  can't wait on `/dev/tty`. Rejected: `tcgetsid`. Python has no `os.tcgetsid`, and `tcgetpgrp` gives the
  same controlling-terminal proof.

**Consequences.**
- Live cards and heads-ups work on macOS terminals. Real-pty tests cover: `y⏎` approves a card; a heads-up
  is `visible()` and takes `y⏎`; stdin on another pty, stdin a pipe, a background process group, and no
  controlling terminal all cancel with `OTHER` and never show the card.
- Mutants: going back to `/dev/tty` plus `st_rdev` fails both positive real-pty tests. Dropping
  `same_terminal` fails `test_stdin_on_another_terminal_cancels`. In production, `is_foreground` would also
  catch it, because it calls `tcgetpgrp` on the same fd. Dropping both fails the other-pty, background and
  no-ctty real-pty cases.
- The `--live` phrase prompt (`hc.cli.live_phrase`) never opened `/dev/tty`. It compares
  `ttyname(stdin)` with `ttyname(stderr)` and reads stdin with blocking reads, which is why it worked live.
