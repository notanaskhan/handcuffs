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

**Addendum (fix-child-session, 2026-12-18; security review LOW of fix-confirm-tty).**
- Residual: on macOS (Darwin 27.2), TIOCSTI works for any process whose controlling terminal is the target,
  even a background process group that ignores SIGTTOU, so a child left in hc's session could push `y⏎` into
  the terminal and approve a card. A process in another session gets `EACCES` (checked in a scratch pty, and
  now in `tests/unit/cli/test_child_tiocsti_real_tty.py`, whose control case shows the injection landing).
- Decision: every process hc starts leads its own session (`start_new_session=True`: CPython calls
  `setsid()` in the child before exec, in C; Python 3.14 `subprocess.Popen`,
  https://docs.python.org/3.14/library/subprocess.html#subprocess.Popen). The sites today: the client
  (`cli/spawn.py`), the version-control child processes for `make hygiene` (`cli/hygiene/gitproc.py`), and
  `open`/`ps` for `make demo` (`cli/demo/apps.py`). Guardrail G-S1 (`tests/guardrails/child_session.py`):
  every starter under brain/hc passes a literal `start_new_session=True` (`posix_spawn`: `setsid=True`);
  starters that can't (`os.system`, `os.fork`, `os.exec*`, `pty.*`, loop `subprocess_exec`, ...) or a starter
  used without being called are refused; planted metas, plus each real site with its keyword stripped.
- One exception, by design: an app tree's client (`hc session`, ADR 0032) keeps the tree's session and
  process group (`spawn.own_session(env)` is False only when `client_env` wrote the app's stop line). The app
  stops a tree with `killpg` and waits for the group to empty, so a detached client would escape both. That
  tree can't be typed into: the app spawns the brain with `POSIX_SPAWN_SETSID`, so it has no controlling
  terminal, and `AppTreePrompter` never reads one (G-B5). G-B3 allows only `start_new_session=own_session(env)`
  on the client's `Popen`. The real-pty test covers this shape too (EACCES).
- Consequences for `hc run`:
  - Ctrl-C (SIGINT to the terminal's foreground group), Ctrl-Z and a terminal hangup no longer reach the
    client. They never had to: the brain handles SIGINT/SIGTERM/SIGHUP (stop first, then cleanup), closes the
    session so a connected client sees EOF, releases what it holds and exits 0 (F033, batch A), and SIGTERMs,
    then SIGKILLs, a client that doesn't leave (`spawn.reap`). If the brain dies outright, the client sees the
    peer gone (socket EOF / missed heartbeats) and leaves. New e2e `tests/e2e/test_run_cli_ctrl_c_ctty.py`: on
    a real controlling terminal, Ctrl-C reaches only the brain, `hc: interrupted.` exit 130, the client never
    sees SIGINT and is gone afterwards.
  - The client's `stopped: signal` path now runs only for a signal sent to the client itself; a terminal
    Ctrl-C is the brain's `signal` stop.
  - The client still writes to the inherited stderr (the terminal); writing needs no controlling terminal.
  - The F036 stop tap / double-Esc is a CGEventTap in the client, not the terminal: unaffected.
  - Hygiene already sets `GIT_TERMINAL_PROMPT=0`, so losing `/dev/tty` changes nothing there.
- Not covered: processes the user starts in the same terminal session (the shell's other jobs) can still
  inject, as with any terminal prompt; F153's pop-up replaces the terminal card. Live checks for batch B: the
  detached client keeps the terminal's Accessibility trust (TCC attributes it to the responsible process, which
  setsid doesn't change), and `pgrep -fl hc-client || echo none` prints `none` after Ctrl-C.
