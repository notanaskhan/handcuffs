"""Where the harness runs commands: this Mac (inside the harness VM) or the VM over ssh from the host.

Every setup step, checker, log read and screenshot is one argv run through `Env.run`, so the same code
works in both modes and tests pass a fake. Nothing here posts input; it only starts the commands it is given.
"""

import shlex
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Result:
    code: int
    stdout: bytes = b""
    stderr: bytes = b""
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.code == 0 and not self.timed_out

    def text(self) -> str:
        return self.stdout.decode("utf-8", "replace").strip()

    def err_text(self) -> str:
        return self.stderr.decode("utf-8", "replace").strip()


class Env(Protocol):
    name: str

    def run(self, argv: Sequence[str], *, timeout: float, stdin: bytes | None = None) -> Result: ...


class Proc(Protocol):
    """A started `hc run` (the direct launcher's child)."""

    @property
    def pid(self) -> int: ...

    def poll(self) -> int | None: ...

    def signal_int(self) -> None: ...

    def kill(self) -> None: ...

    def wait(self, timeout: float) -> int | None: ...


def _run(argv: Sequence[str], timeout: float, stdin: bytes | None) -> Result:
    try:
        done = subprocess.run(list(argv), input=stdin, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        return Result(124, exc.stdout or b"", exc.stderr or b"", timed_out=True)
    except OSError as exc:
        return Result(127, b"", str(exc).encode())
    return Result(done.returncode, done.stdout, done.stderr)


@dataclass
class LocalEnv:
    """Commands on this machine (the harness itself runs inside the VM, started from Terminal)."""

    name: str = "local"

    def run(self, argv: Sequence[str], *, timeout: float, stdin: bytes | None = None) -> Result:
        return _run(argv, timeout, stdin)


@dataclass
class SshEnv:
    """Commands in the VM over ssh (key auth, BatchMode: never a password prompt). The remote shell gets one
    quoted command line built with shlex.join, so arguments are never re-split or expanded."""

    host: str
    options: Sequence[str] = field(default_factory=lambda: ("-o", "BatchMode=yes", "-o", "ConnectTimeout=10"))
    name: str = "ssh"

    def __post_init__(self) -> None:
        if not self.host or self.host.startswith("-") or any(c.isspace() for c in self.host):
            raise ValueError("ssh host must be a plain [user@]host")

    def argv(self, argv: Sequence[str]) -> list[str]:
        return ["/usr/bin/ssh", *self.options, self.host, "--", shlex.join(list(argv))]

    def run(self, argv: Sequence[str], *, timeout: float, stdin: bytes | None = None) -> Result:
        return _run(self.argv(argv), timeout, stdin)


@dataclass
class PopenProc:
    popen: subprocess.Popen[bytes]

    @property
    def pid(self) -> int:
        return self.popen.pid

    def poll(self) -> int | None:
        return self.popen.poll()

    def signal_int(self) -> None:
        import signal

        if self.popen.poll() is None:
            self.popen.send_signal(signal.SIGINT)

    def kill(self) -> None:
        if self.popen.poll() is None:
            self.popen.kill()

    def wait(self, timeout: float) -> int | None:
        try:
            return self.popen.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None


def popen(
    argv: Sequence[str], *, env: Mapping[str, str], cwd: str | None, out_path: str, err_path: str
) -> Proc:
    """Start `argv` with stdin from /dev/null (no terminal: the confirm card cancels, never approves)."""
    with open(out_path, "wb") as out, open(err_path, "wb") as err:
        child = subprocess.Popen(
            list(argv), stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=dict(env), cwd=cwd
        )
    return PopenProc(child)
