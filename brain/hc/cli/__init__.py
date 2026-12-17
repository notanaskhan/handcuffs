"""Command-line entry point. Commands arrive with their features (F029 observe, F030 run).

Everything the CLI prints, logs or dumps on a crash goes through `hc.core.redact` (F087):
`setup_logging()` puts one scrubbed stderr handler on the root logger (so `hc.*`, `py.warnings` and
`asyncio` records all pass through it), puts the scrub filter on every handler already on root, `hc`
and its child loggers, captures warnings into logging, and installs `sys.excepthook` and
`threading.excepthook` replacements that scrub the whole formatted exception (chained causes and notes
included). Echoed user text is scrubbed before it is printed. Handlers added after setup are not covered:
add them with `redact.install(handler)`.

`hc observe --app <name|bundle id>` (F029): this module owns the listener and the client child (the only
place allowed to spawn); `hc.session.observe_once` does the protocol work. See the observe section below.
"""

import asyncio
import contextlib
import fcntl
import logging
import os
import signal
import stat
import subprocess
import sys
import threading
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any, Protocol, TextIO

from hc import __version__
from hc.cli.serve import build_server as build_server  # F037 server + ticket-key wiring (re-exported)
from hc.core import redact
from hc.core.clock import Clock, SystemClock
from hc.server.paths import RunDirError
from hc.server.server import SessionEvent, SessionHandle
from hc.server.token import new_session_token
from hc.session import observe_once
from hc.session import observe_text as text
from hc.session.observe_once import Outcome, Target


class _Stderr(logging.StreamHandler):  # type: ignore[type-arg]
    """Writes to whatever `sys.stderr` is at emit time (tests swap it)."""

    hc_cli = True

    def emit(self, record: logging.LogRecord) -> None:
        self.stream = sys.stderr
        super().emit(record)


def _write_crash(header: str, kind: type[BaseException], value: BaseException | None,
                 tb: TracebackType | None) -> None:  # fmt: skip
    try:
        text = "".join(traceback.format_exception(kind, value, tb))
    except Exception:
        text = f"{kind.__name__}: [unprintable]\n"
    sys.stderr.write(redact.scrub_text(header + text))


def _excepthook(kind: type[BaseException], value: BaseException, tb: TracebackType | None) -> None:
    _write_crash("", kind, value, tb)


def _thread_excepthook(args: threading.ExceptHookArgs) -> None:
    if args.exc_type is SystemExit:
        return  # as the default hook: a thread's SystemExit is silent
    name = args.thread.name if args.thread is not None else threading.get_ident()
    _write_crash(f"Exception in thread {name}:\n", args.exc_type, args.exc_value, args.exc_traceback)


_excepthook.hc_scrub = True  # type: ignore[attr-defined]
_thread_excepthook.hc_scrub = True  # type: ignore[attr-defined]


def _hc_loggers() -> list[logging.Logger]:
    named = list(logging.Logger.manager.loggerDict.items())
    children = [lg for name, lg in named if name.startswith("hc.") and isinstance(lg, logging.Logger)]
    return [logging.getLogger(), logging.getLogger("hc"), *children]


def setup_logging() -> None:
    """Scrub everything the process logs or dumps on a crash (see the module docstring). Idempotent."""
    root = logging.getLogger()
    if not any(getattr(handler, "hc_cli", False) for handler in root.handlers):
        root.addHandler(redact.install(_Stderr(sys.stderr), logging.WARNING))
    for logger in _hc_loggers():
        for handler in logger.handlers:
            redact.install(handler)
    logging.captureWarnings(True)  # `py.warnings` records propagate to the root handler
    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook


def main(argv: list[str] | None = None) -> int:
    setup_logging()
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["observe"]:
        return observe_main(args[1:])
    if args in ([], ["--version"]):
        print(f"hc {__version__} (handcuffs) — no commands yet; Rehearsal is the default when they land")
        return 0
    print(f"hc: unknown command {redact.scrub(args[0])!r}", file=sys.stderr)
    return 2


# --- hc observe (F029) ------------------------------------------------------------------------------------
# Spawning (docs checked 2026-12-17, Python 3.14): subprocess.Popen with an argument list, shell=False, an
# absolute path (so no PATH search), close_fds=True and pass_fds=(token read end,), no preexec_fn: CPython's
# _posixsubprocess forks and execs in C, so no Python runs between fork and exec while we hold the listener.
# https://docs.python.org/3.14/library/subprocess.html#subprocess.Popen
# os.pipe() fds are non-inheritable (PEP 446); pass_fds re-enables only the read end, in the child only.
# os.pipe2 is not available on macOS. https://docs.python.org/3.14/library/os.html#os.pipe

CLIENT_ENV_KEEP = ("HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE")  # never keys, PATH or DYLD_*
_APP_BUILD = Path(__file__).resolve().parents[2] / "app" / ".build"
CLIENT_CANDIDATES = (_APP_BUILD / "debug" / "hc-client", _APP_BUILD / "release" / "hc-client")
DEFAULT_RUN_DIR = Path.home() / "Library/Application Support/handcuffs/run"
REAP_S = 1.0
LOST_GRACE_S = 0.5
POLL_S = 0.01


class Child(Protocol):
    def poll(self) -> int | None: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...


Spawner = Callable[[Path, dict[str, str], int], Child]


def client_path(env: Mapping[str, str], candidates: tuple[Path, ...] = CLIENT_CANDIDATES) -> Path | None:
    """HC_CLIENT_PATH (absolute only), else the package build next to this checkout. Never a PATH lookup."""
    override = env.get("HC_CLIENT_PATH")
    if override is not None:
        path = Path(override)
        return path if path.is_absolute() else None
    return next((p for p in candidates if p.is_absolute() and p.is_file()), None)


def client_env(token_fd: int, socket: Path, base: Mapping[str, str]) -> dict[str, str]:
    """The child's whole environment: a few home/locale keys, the token fd number and the socket path."""
    env = {key: base[key] for key in CLIENT_ENV_KEEP if key in base}
    env["HC_SESSION_TOKEN_FD"] = str(token_fd)
    env["HC_SOCKET"] = str(socket)
    return env


def spawn_client(
    path: Path, env: dict[str, str], token_fd: int, *, stdout: Any = subprocess.DEVNULL
) -> Child:
    if not path.is_absolute():
        raise ValueError("the client path must be absolute")
    return subprocess.Popen([str(path)], env=env, pass_fds=(token_fd,), close_fds=True, shell=False,
                            stdin=subprocess.DEVNULL, stdout=stdout)  # fmt: skip


def start_client(path: Path, token: str, socket: Path, spawn: Spawner, base_env: Mapping[str, str]) -> Child:
    """Writes the token + newline into a fresh pipe and closes the write end, then spawns with only the
    read end inherited (named by HC_SESSION_TOKEN_FD, always >= 3) and closes the parent's copy of it."""
    read_fd, write_fd = os.pipe()
    try:
        if read_fd < 3:  # stdin/stdout/stderr were closed: never hand the client one of 0-2
            moved = fcntl.fcntl(read_fd, fcntl.F_DUPFD_CLOEXEC, 3)
            os.close(read_fd)
            read_fd = moved
        data = (token + "\n").encode("ascii")
        written = 0
        while written < len(data):
            written += os.write(write_fd, data[written:])
        os.close(write_fd)
        write_fd = -1
        return spawn(path, client_env(read_fd, socket, base_env), read_fd)
    finally:
        if write_fd >= 0:
            os.close(write_fd)
        os.close(read_fd)


@dataclass(kw_only=True)
class ObserveConfig:
    run_dir: Path
    timing_dir: Path | None = None
    client: Path | None = None
    spawn: Spawner = spawn_client
    clock: Clock = field(default_factory=SystemClock)
    tag: str | None = None  # the fence tag; fresh per run unless a test injects one
    # Never shown in repr: it may hold provider keys (only CLIENT_ENV_KEEP reaches the child).
    base_env: Mapping[str, str] = field(default_factory=lambda: dict(os.environ), repr=False)
    stdout: TextIO = field(default_factory=lambda: sys.stdout)
    stderr: TextIO = field(default_factory=lambda: sys.stderr)
    hello_timeout_s: float = 5.0
    reply_grace_s: float = observe_once.REPLY_GRACE_S


async def _exit_within(child: Child, seconds: float | None) -> int | None:
    loop = asyncio.get_running_loop()
    deadline = None if seconds is None else loop.time() + seconds
    while (code := child.poll()) is None:
        if deadline is not None and loop.time() >= deadline:
            return None
        await asyncio.sleep(POLL_S)
    return code


async def _reap(child: Child) -> None:
    if child.poll() is not None:
        return
    child.terminate()
    if await _exit_within(child, REAP_S) is None:
        child.kill()
        await _exit_within(child, REAP_S)


def _usable(path: Path) -> bool:
    return path.is_absolute() and path.is_file() and os.access(path, os.X_OK)


def trusted_client(path: Path) -> bool:
    """The binary and its directory are ours and not group- or world-writable, whether the path came from
    HC_CLIENT_PATH or the default build path (security review LOW). It inherits the terminal's
    Accessibility trust, so nobody else may be able to swap it. HC_CLIENT_PATH should move to user config
    (with the same check) when config lands."""
    for item in (path, path.parent):
        try:
            info = os.stat(item)
        except OSError:
            return False
        if info.st_uid != os.getuid() or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            return False
    return True


class _ObserveRun:
    def __init__(self, target: Target, cfg: ObserveConfig) -> None:
        self.target, self.cfg = target, cfg
        self.token = new_session_token()
        self.inbox = observe_once.Inbox()
        self.lost = asyncio.Event()
        self.authed: asyncio.Future[SessionHandle] = asyncio.get_running_loop().create_future()
        self.child: Child | None = None
        self.started = False
        self.timing = observe_once.open_timing(cfg.timing_dir, cfg.clock)
        # F037: real per-session ticket keys (observe sends no act, but the hello key is the gate's).
        self.server, _ = build_server(cfg.run_dir, self.token, handler=self.inbox.handle, clock=cfg.clock,
                                      on_session=self._on_session)  # fmt: skip

    def _on_session(self, event: SessionEvent) -> None:
        if event.kind == "authenticated" and event.handle is not None and not self.authed.done():
            self.authed.set_result(event.handle)
        elif event.kind == "disconnected":
            self.lost.set()

    async def main(self) -> Outcome:
        """SIGINT, SIGTERM and SIGHUP become a cancel; cleanup always runs before the outcome returns."""
        loop, task = asyncio.get_running_loop(), asyncio.current_task()
        assert task is not None
        interrupted: list[int] = []

        def stop() -> None:
            if not interrupted:
                interrupted.append(1)
                task.cancel()

        signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)  # a closed terminal cleans up too
        previous = {sig: signal.getsignal(sig) for sig in signals}
        for sig in signals:
            loop.add_signal_handler(sig, stop)
        try:
            try:
                return await self._run()
            except asyncio.CancelledError:
                if not interrupted:
                    raise
                task.uncancel()
                return Outcome(text.EXIT_INTERRUPTED, stderr=text.INTERRUPTED)
            finally:
                await self._cleanup()
        finally:
            for sig in signals:  # put back whatever was there (asyncio.run's own SIGINT handler included)
                loop.remove_signal_handler(sig)
                if previous[sig] is not None:
                    signal.signal(sig, previous[sig])

    async def _run(self) -> Outcome:
        try:
            await self.server.start()
        except RunDirError:
            return Outcome(text.EXIT_BRAIN_RUNNING, stderr=text.BRAIN_RUNNING)
        self.started = True
        path, socket = self.cfg.client, self.server.path
        if path is None or socket is None or not _usable(path):
            return Outcome(text.EXIT_NO_CLIENT, stderr=text.CLIENT_MISSING)
        if not trusted_client(path):
            return Outcome(text.EXIT_NO_CLIENT, stderr=text.CLIENT_UNTRUSTED)
        start = self.cfg.clock.monotonic_ns()
        try:
            self.child = start_client(path, self.token, socket, self.cfg.spawn, self.cfg.base_env)
        except OSError:
            return Outcome(text.EXIT_NO_CLIENT, stderr=text.CLIENT_MISSING)
        exited = asyncio.ensure_future(_exit_within(self.child, None))
        try:
            handle = await self._hello(exited)
            ms = max(0, self.cfg.clock.monotonic_ns() - start) / 1e6
            outcome = "ok" if isinstance(handle, SessionHandle) else "error"
            observe_once.record_span(self.timing, "transport", ms, app=self.target.bundle_id, outcome=outcome)
            if not isinstance(handle, SessionHandle):
                return handle
            exited.add_done_callback(lambda _: self.lost.set())
            result = await observe_once.observe_once(
                handle.send,
                self.target,
                self.inbox,
                self.lost,
                clock=self.cfg.clock,
                timing=self.timing,
                tag=self.cfg.tag or observe_once.fence_tag(),
                transport_ms=ms,
                grace_s=self.cfg.reply_grace_s,
            )
            if result.lost and await _exit_within(self.child, LOST_GRACE_S) == text.CLIENT_NOT_TRUSTED:
                return Outcome(text.EXIT_NOT_TRUSTED, stderr=text.GRANT_ACCESSIBILITY)
            return result
        finally:
            exited.cancel()

    async def _hello(self, exited: asyncio.Future[int | None]) -> SessionHandle | Outcome:
        waiting: set[asyncio.Future[Any]] = {self.authed, exited}
        done, _ = await asyncio.wait(waiting, timeout=self.cfg.hello_timeout_s,
                                     return_when=asyncio.FIRST_COMPLETED)  # fmt: skip
        if self.authed in done:
            return self.authed.result()
        if exited in done:
            if exited.result() == text.CLIENT_NOT_TRUSTED:
                return Outcome(text.EXIT_NOT_TRUSTED, stderr=text.GRANT_ACCESSIBILITY)
            return Outcome(text.EXIT_NO_CLIENT, stderr=text.CLIENT_EXITED)
        return Outcome(text.EXIT_NO_CLIENT, stderr=text.NO_HELLO)

    async def _cleanup(self) -> None:
        """Kill and reap the child, close the server (removes our socket), drop the run dir if empty."""
        if self.child is not None:
            await _reap(self.child)
        await self.server.close()
        if self.timing is not None:
            self.timing.close()
        if self.started:
            with contextlib.suppress(OSError):
                os.rmdir(self.cfg.run_dir)


def _emit(cfg: ObserveConfig, outcome: Outcome) -> int:
    if outcome.stdout:
        cfg.stdout.write(outcome.stdout)
        cfg.stdout.flush()
    if outcome.stderr:
        cfg.stderr.write(outcome.stderr + "\n")
        cfg.stderr.flush()
    return outcome.code


async def run_observe(app: str, cfg: ObserveConfig) -> int:
    """`hc observe --app <app>` end to end; returns the exit code (hc.session.observe_text)."""
    target = observe_once.resolve_target(app)
    if isinstance(target, Outcome):
        return _emit(cfg, target)
    return _emit(cfg, await _ObserveRun(target, cfg).main())


def _app_arg(args: list[str]) -> str | None:
    if len(args) == 2 and args[0] == "--app":
        value = args[1]
    elif len(args) == 1 and args[0].startswith("--app="):
        value = args[0].removeprefix("--app=")
    else:
        return None
    return value or None


def observe_main(args: list[str]) -> int:
    app = _app_arg(args)
    if app is None:
        print(text.USAGE, file=sys.stderr)
        return text.EXIT_USAGE
    cfg = ObserveConfig(run_dir=DEFAULT_RUN_DIR, timing_dir=observe_once.default_timing_dir(),
                        client=client_path(os.environ))  # fmt: skip
    return asyncio.run(run_observe(app, cfg))


if __name__ == "__main__":
    raise SystemExit(main())
