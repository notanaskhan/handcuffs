"""The client link both commands share (F029, F030): listener, spawn, hello, signals and cleanup.

`Link.main(body)` starts the server, checks and spawns the client, waits for its hello, records the
`transport` span and hands the authenticated `send` to `body`. SIGINT, SIGTERM and SIGHUP become a
cancel (exit 130); cleanup always runs before the outcome returns: close the server first (the client gets
EOF and leaves by itself; the server drops the run dir if empty, under its lock), then reap the child
(SIGTERM only if it hasn't exited within CLOSE_GRACE_S), and the previous signal handlers are put back.

Stop (F034): the link owns the run's `StopSwitch`. A signal stops it (source `signal`) before the main task
is cancelled; a lost client (a disconnect other than the server's own close, or the child exiting) stops it
with `peer_lost`, but only while the body runs: a disconnect after the body returned is a normal end. No
`stopped` reply goes out on a signal or a lost client. Cleanup waits (bounded) for the stopped tasks to
unwind before the server closes.

Stop tap (F035): the run's TapWatch, if given, gets the hello's capabilities on `authenticated` (before any
message is dispatched, so the hello always precedes the heartbeats the Router feeds it).

Live (F036): the run's ArmExchange, if given, is drained in cleanup after the stopped tasks unwind and before
the server closes, so an owed `disarm` reaches the client before its EOF (each is bounded, 0.1 s).
"""

import asyncio
import contextlib
import os
import signal
import sys
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

from hc.cli.serve import build_server
from hc.cli.spawn import (
    CLOSE_GRACE_S,
    Child,
    Spawner,
    exit_within,
    reap,
    spawn_client,
    start_client,
    trusted_client,
    usable,
)
from hc.core.clock import Clock, SystemClock
from hc.server.paths import RunDirError
from hc.server.server import SessionEvent, SessionHandle
from hc.server.token import new_session_token
from hc.session import observe_once
from hc.session import observe_text as text
from hc.session.arming import ArmExchange
from hc.session.observe_once import Outcome
from hc.session.stop import StopSwitch
from hc.session.tap_watch import TapWatch

LOST_GRACE_S = 0.5
TEST_CLIENT_REFUSED = "hc: this app helper is a test build and can't be used by hc run."
Body = Callable[[Callable[[Any], Awaitable[None]], asyncio.Event, float], Awaitable[Outcome]]


@dataclass(kw_only=True)
class LinkConfig:
    run_dir: Path
    timing_dir: Path | None = None
    client: Path | None = None
    spawn: Spawner = spawn_client
    clock: Clock = field(default_factory=SystemClock)
    # Never shown in repr: it may hold provider keys (only CLIENT_ENV_KEEP reaches the child).
    base_env: Mapping[str, str] = field(default_factory=lambda: dict(os.environ), repr=False)
    stdout: TextIO = field(default_factory=lambda: sys.stdout)
    stderr: TextIO = field(default_factory=lambda: sys.stderr)
    hello_timeout_s: float = 5.0
    private_app: str | None = None  # F042: Private mode's one app, handed to the client as HC_PRIVATE_APP
    # F033: False for --no-release-replay (the client then leaves held-input files from earlier sessions)
    release_replay: bool = True
    # F101 (ADR 0032): an app tree's stop line (validated by `hc session`). It goes only to the client, and
    # the link closes its own copy right after the spawn, so the app holds the only write end and the client
    # the only read end. The brain never reads it.
    app_stop_fd: int | None = None
    # F033: the server's liveness sleep (heartbeats, watchdog); tests pair it with their FakeClock
    server_sleep: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep, repr=False)


class Link:
    def __init__(
        self, cfg: LinkConfig, app_bundle_id: str, handler: Callable[[Any], Awaitable[None]],
        switch: StopSwitch, *, tap: TapWatch | None = None, arming: ArmExchange | None = None,
    ) -> None:  # fmt: skip
        """No I/O here: the server is built, not started, so the caller can still refuse to run."""
        self.cfg, self.app = cfg, app_bundle_id
        self.switch = switch  # the run's one switch (required: the Router and the session share it)
        self.tap = tap  # F035: the run's one TapWatch (shared with the Router)
        self.arming = arming  # F036: its owed disarms are drained before the session closes
        self._body_running = False
        self.token = new_session_token()
        self.lost = asyncio.Event()
        self.authed: asyncio.Future[SessionHandle] = asyncio.get_running_loop().create_future()
        self.child: Child | None = None
        self.timing = observe_once.open_timing(cfg.timing_dir, cfg.clock)
        # F037: real per-session ticket keys; the issuer goes to the session's dispatcher.
        self.server, wiring = build_server(cfg.run_dir, self.token, handler=handler, clock=cfg.clock,
                                           sleep=cfg.server_sleep,
                                           on_session=self._on_session)  # fmt: skip
        self.issuer = wiring.issuer
        self.outbox = self.server.outbox  # F049: the act sender's outbox is the server's

    def _on_session(self, event: SessionEvent) -> None:
        if event.kind == "authenticated" and event.handle is not None and not self.authed.done():
            if self.tap is not None:
                self.tap.hello(event.handle.capabilities)
            self.authed.set_result(event.handle)
        elif event.kind == "refused":  # F049 W1: a test-build client never serves `hc run`
            self.cfg.stderr.write(TEST_CLIENT_REFUSED + "\n")
            self.cfg.stderr.flush()
        elif event.kind == "disconnected":
            if event.reason != "server_close":
                self._stop("peer_lost")
            self.lost.set()

    def _child_exited(self) -> None:
        self._stop("peer_lost")
        self.lost.set()

    def _stop(self, source: str) -> None:
        """A brain-side trigger: only while the body runs (afterwards it is a normal end). Never raises."""
        if not self._body_running and source == "peer_lost":
            return
        start = self.cfg.clock.monotonic_ns()
        if self.switch.stop(source).first:
            self.switch.record_spans(self.timing, max(0, self.cfg.clock.monotonic_ns() - start) / 1e6)

    def _close_stop_line(self) -> None:
        """F101: the brain's copy of the app's stop line is closed once the client has it (or couldn't)."""
        fd, self.cfg.app_stop_fd = self.cfg.app_stop_fd, None
        if fd is not None:
            with contextlib.suppress(OSError):
                os.close(fd)

    def close_unstarted(self) -> None:
        self._close_stop_line()
        if self.timing is not None:
            self.timing.close()

    async def main(self, body: Body) -> Outcome:
        loop, task = asyncio.get_running_loop(), asyncio.current_task()
        assert task is not None
        interrupted: list[int] = []

        def stop() -> None:
            if not interrupted:
                interrupted.append(1)
                try:
                    self._stop("signal")  # every agent stops first (F034), then the run is cancelled
                finally:
                    task.cancel()  # even if the stop raised: Ctrl-C always ends the run

        signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)  # a closed terminal cleans up too
        previous = {sig: signal.getsignal(sig) for sig in signals}
        for sig in signals:
            loop.add_signal_handler(sig, stop)
        try:
            try:
                outcome = await self._run(body)
            except asyncio.CancelledError:
                if not interrupted:
                    raise
                task.uncancel()
                outcome = Outcome(text.EXIT_INTERRUPTED, stderr=text.INTERRUPTED)
            finally:
                await self._cleanup_after(interrupted, task)
            if interrupted:  # a signal that raced the body's own end (e.g. a wire stop) still exits 130
                return Outcome(text.EXIT_INTERRUPTED, stderr=text.INTERRUPTED)
            return outcome
        finally:
            for sig in signals:  # put back whatever was there (asyncio.run's own SIGINT handler included)
                loop.remove_signal_handler(sig)
                if previous[sig] is not None:
                    signal.signal(sig, previous[sig])

    async def _run(self, body: Body) -> Outcome:
        try:
            await self.server.start()
        except RunDirError:
            return Outcome(text.EXIT_BRAIN_RUNNING, stderr=text.BRAIN_RUNNING)
        path, socket = self.cfg.client, self.server.path
        if path is None or socket is None or not usable(path):
            return Outcome(text.EXIT_NO_CLIENT, stderr=text.CLIENT_MISSING)
        if not trusted_client(path):
            return Outcome(text.EXIT_NO_CLIENT, stderr=text.CLIENT_UNTRUSTED)
        start = self.cfg.clock.monotonic_ns()
        try:
            self.child = start_client(path, self.token, socket, self.cfg.spawn, self.cfg.base_env,
                                      self.cfg.private_app, self.cfg.release_replay,
                                      self.cfg.app_stop_fd)  # fmt: skip
        except OSError:
            return Outcome(text.EXIT_NO_CLIENT, stderr=text.CLIENT_MISSING)
        finally:
            self._close_stop_line()
        exited = asyncio.ensure_future(exit_within(self.child, None))
        try:
            handle = await self._hello(exited)
            ms = max(0, self.cfg.clock.monotonic_ns() - start) / 1e6
            outcome = "ok" if isinstance(handle, SessionHandle) else "error"
            observe_once.record_span(self.timing, "transport", ms, app=self.app, outcome=outcome)
            if not isinstance(handle, SessionHandle):
                return handle
            exited.add_done_callback(lambda _: self._child_exited())
            self._body_running = True
            try:
                result = await body(handle.send, self.lost, ms)
            finally:
                self._body_running = False
            if result.lost:
                code = await exit_within(self.child, LOST_GRACE_S)
                if code == text.CLIENT_NOT_TRUSTED:
                    return Outcome(text.EXIT_NOT_TRUSTED, stderr=text.GRANT_ACCESSIBILITY)
                if code == text.CLIENT_QUIT_EVENT:  # F069: a quit Apple Event is a stop, not a crash
                    return Outcome(text.EXIT_STOPPED, stderr=text.CLIENT_QUIT)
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
            if exited.result() == text.CLIENT_QUIT_EVENT:
                return Outcome(text.EXIT_STOPPED, stderr=text.CLIENT_QUIT)
            return Outcome(text.EXIT_NO_CLIENT, stderr=text.CLIENT_EXITED)
        return Outcome(text.EXIT_NO_CLIENT, stderr=text.NO_HELLO)

    async def _cleanup_after(self, interrupted: list[int], task: asyncio.Task[Any]) -> None:
        """Cleanup always finishes: a signal landing during it (its own cancel) is absorbed, then it runs
        again to the end (each step is idempotent)."""
        try:
            await self._cleanup()
        except asyncio.CancelledError:
            if not interrupted:
                raise
            task.uncancel()
            await self._cleanup()

    async def _cleanup(self) -> None:
        self._close_stop_line()  # F101: also when the run ended before the spawn
        await self.switch.drained()  # bounded: the stopped tasks unwind before the server closes
        if self.arming is not None:
            await self.arming.drain()  # F036: the owed disarm goes out before the client's EOF (bounded)
        # Batch A: close the session first. A connected client sees EOF, releases what it holds and exits 0
        # (F033), so it never sends a `stop{signal}` into a run that already ended; SIGTERM is the fallback
        # after CLOSE_GRACE_S. A client that never said hello gets SIGTERM at once, as before.
        await self.server.close()
        if self.child is not None:
            await reap(self.child, CLOSE_GRACE_S if self.authed.done() else 0.0)
        if self.timing is not None:
            self.timing.close()


def emit(cfg: LinkConfig, outcome: Outcome) -> int:
    if outcome.stdout:
        cfg.stdout.write(outcome.stdout)
        cfg.stdout.flush()
    if outcome.stderr:
        cfg.stderr.write(outcome.stderr + "\n")
        cfg.stderr.flush()
    return outcome.code
