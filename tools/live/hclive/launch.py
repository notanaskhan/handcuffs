"""Starting `hc run "<task>" --app <bundle> --live --harness-confirm` in the VM.

hc refuses to run from ssh, tmux or a launchd job (it must know which app hosts it, hc.cli.host), so hc has to
be a descendant of a GUI terminal in the VM:
- `DirectLauncher`: the harness itself runs in the VM, started from Terminal.app; hc is its child, stdin from
  /dev/null (no terminal: a confirm card cancels, never approves).
- `TerminalLauncher`: the harness drives the VM over ssh; it asks the VM's Terminal.app (AppleScript `do
  script`) to start hc in the background with stdin from /dev/null, writing pid, exit code, stdout and stderr
  to a per-run folder that the harness polls and reads back through the Env.
Both set HC_HARNESS_VM=1 for hc only. hc still checks the VM itself and still needs Live to arm.
"""

import os
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from hclive import osa
from hclive.env import Env, Proc, popen


def hc_argv(hc: Sequence[str], task: str, app: str) -> list[str]:
    return [*hc, "run", task, "--app", app, "--live", "--harness-confirm"]


class Running(Protocol):
    def poll(self) -> int | None: ...

    def stop(self) -> None: ...

    def wait(self, timeout: float) -> int | None: ...

    def output(self) -> tuple[str, str]: ...


class Launcher(Protocol):
    def start(self, argv: Sequence[str], run_dir: str) -> Running: ...


@dataclass
class DirectRun:
    proc: Proc
    out: Path
    err: Path

    def poll(self) -> int | None:
        return self.proc.poll()

    def stop(self) -> None:
        """SIGINT first (hc disarms Live and exits 130), then SIGKILL if it doesn't go within 5 s."""
        self.proc.signal_int()
        if self.proc.wait(5) is None:
            self.proc.kill()
            self.proc.wait(5)

    def wait(self, timeout: float) -> int | None:
        return self.proc.wait(timeout)

    def output(self) -> tuple[str, str]:
        return (
            self.out.read_text("utf-8", "replace") if self.out.exists() else "",
            self.err.read_text("utf-8", "replace") if self.err.exists() else "",
        )


@dataclass
class DirectLauncher:
    cwd: str | None = None

    def start(self, argv: Sequence[str], run_dir: str) -> Running:
        folder = Path(run_dir)
        folder.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "HC_HARNESS_VM": "1"}
        out, err = folder / "hc.stdout", folder / "hc.stderr"
        return DirectRun(popen(argv, env=env, cwd=self.cwd, out_path=str(out), err_path=str(err)), out, err)


def terminal_script(argv: Sequence[str], cwd: str, folder: str) -> str:
    """The shell line Terminal runs: hc in the background, its pid and exit code written to `folder`."""
    q = shlex.quote
    cmd = shlex.join(list(argv))
    return (
        f"mkdir -p {q(folder)} && cd {q(cwd)} && (HC_HARNESS_VM=1 {cmd} </dev/null "
        f">{q(folder + '/hc.stdout')} 2>{q(folder + '/hc.stderr')} & echo $! >{q(folder + '/pid')}; "
        f"wait $!; echo $? >{q(folder + '/exit')})"
    )


@dataclass
class TerminalRun:
    env: Env
    folder: str

    def _read(self, name: str) -> str | None:
        got = self.env.run(["/bin/cat", f"{self.folder}/{name}"], timeout=15)
        return got.stdout.decode("utf-8", "replace") if got.ok else None

    def poll(self) -> int | None:
        text = self._read("exit")
        return int(text.strip()) if text is not None and text.strip().lstrip("-").isdigit() else None

    def stop(self) -> None:
        """INT, then TERM, then KILL, 5 s apart (a non-interactive shell's background job may ignore INT)."""
        pid = (self._read("pid") or "").strip()
        if not pid.isdigit():
            return
        for sig in ("-INT", "-TERM", "-KILL"):
            self.env.run(["/bin/kill", sig, pid], timeout=10)
            if self.wait(5) is not None:
                return

    def wait(self, timeout: float) -> int | None:
        import time

        end = time.monotonic() + timeout
        while time.monotonic() < end:
            code = self.poll()
            if code is not None:
                return code
            time.sleep(0.5)
        return self.poll()

    def output(self) -> tuple[str, str]:
        return self._read("hc.stdout") or "", self._read("hc.stderr") or ""


@dataclass
class TerminalLauncher:
    env: Env
    cwd: str  # the repo checkout inside the VM

    def start(self, argv: Sequence[str], run_dir: str) -> Running:
        line = terminal_script(argv, self.cwd, run_dir)
        got = osa.run(self.env, f'tell application "Terminal" to do script {osa.quote(line)}', timeout=20)
        if not got.ok:
            raise OSError(f"Terminal didn't start hc: {got.err_text()[:200]}")
        return TerminalRun(self.env, run_dir)
