"""F101 test-only wrapper: runs `hc session`'s `run_session` in a real subprocess, as the menu-bar app would
start it (HC_APP_FD / HC_APP_STOP_FD inherited), with the e2e FakeSpawner (never a real client, never a real
tap) and a scripted FakeProvider. Production code has no test seam; all of it lives here (G-B4).

usage: python -m e2e.app_session_wrapper MODE RUN_DIR REPORT
  plain  - a normal tree
  hang   - blocks the event loop forever once the tree is ready (the lifeline must hard-exit it)
  pty    - first takes its stdin (a pty slave) as its controlling terminal, then runs a normal tree; the
           report says whether /dev/tty was openable and counts confirmations and /dev/tty opens
"""

import asyncio
import fcntl
import io
import json
import os
import sys
import termios
import time
from pathlib import Path
from typing import Any

from e2e.app_side import answering
from e2e.support import FakeSpawner
from hc.cli import session_cmd
from hc.cli.session_cmd import SessionConfig, run_session, take_fds
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Text
from hc.safety import tickets
from hc.session import confirm_terminal
from hc.session.run_once import RunSettings


def main() -> int:
    mode, run_dir, report_path = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    report: dict[str, Any] = {"confirmed": 0, "tty_opens": 0}
    if mode == "pty":
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
        try:
            os.close(os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY))
            report["tty_ok"] = True
        except OSError:
            report["tty_ok"] = False
        real_confirmed, real_open = tickets.confirmed, confirm_terminal.open_tty

        def confirmed(*a: Any, **k: Any) -> Any:
            report["confirmed"] += 1
            return real_confirmed(*a, **k)

        def open_tty() -> int:
            report["tty_opens"] += 1
            return real_open()

        tickets.confirmed = confirmed  # type: ignore[assignment]
        confirm_terminal.open_tty = open_tty
    fds = take_fds(os.environ)
    assert not isinstance(fds, str), fds
    if mode == "hang":
        real_state = session_cmd.Tree.state

        def state(self: Any, phase: Any, app: Any = None) -> None:
            real_state(self, phase, app)
            if phase == "ready":
                asyncio.get_running_loop().call_soon(time.sleep, 3600)  # the loop never runs again

        session_cmd.Tree.state = state  # type: ignore[method-assign]
    client = run_dir.parent / "hc-client-stub"
    client.write_text("#!/bin/sh\nexit 99\n")
    client.chmod(0o755)
    cfg = SessionConfig(
        run_dir=run_dir,
        timing_dir=None,
        client=client,
        spawn=FakeSpawner(answering),
        clock=FakeClock(),
        base_env={"HOME": str(run_dir.parent)},
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        hello_timeout_s=10.0,
        host=lambda: frozenset({"dev.handcuffs.app"}),
        language=lambda: "en",
        settings=RunSettings(
            provider=FakeProvider([Text("tap e1\n"), Text("keys cmd+backspace\n")]),
            model="fake-model",
            reply_grace_s=1.0,
        ),
        app_fd=fds[0],
        app_stop_fd=fds[1],
        lifeline_grace_s=0.5,
    )
    code = asyncio.run(run_session(cfg))
    report["code"] = code
    report_path.write_text(json.dumps(report))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
