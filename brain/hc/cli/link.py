"""The client link both commands share (F029, F030): listener, spawn, hello, signals and cleanup.

`Link.main(body)` starts the server, checks and spawns the client, waits for its hello, records the
`transport` span and hands the authenticated `send` to `body`. SIGINT, SIGTERM and SIGHUP become a
cancel (exit 130); cleanup (kill and reap the child, close the server, drop the run dir if empty) always
runs before the outcome returns, and the previous signal handlers are put back.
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
from hc.cli.spawn import Child, Spawner, exit_within, reap, spawn_client, start_client, trusted_client, usable
from hc.core.clock import Clock, SystemClock
from hc.server.paths import RunDirError
from hc.server.server import SessionEvent, SessionHandle
from hc.server.token import new_session_token
from hc.session import observe_once
from hc.session import observe_text as text
from hc.session.observe_once import Outcome

LOST_GRACE_S = 0.5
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


class Link:
    def __init__(
        self, cfg: LinkConfig, app_bundle_id: str, handler: Callable[[Any], Awaitable[None]]
    ) -> None:
        """No I/O here: the server is built, not started, so the caller can still refuse to run."""
        self.cfg, self.app = cfg, app_bundle_id
        self.token = new_session_token()
        self.lost = asyncio.Event()
        self.authed: asyncio.Future[SessionHandle] = asyncio.get_running_loop().create_future()
        self.child: Child | None = None
        self.started = False
        self.timing = observe_once.open_timing(cfg.timing_dir, cfg.clock)
        # F037: real per-session ticket keys; the issuer goes to the session's dispatcher.
        self.server, wiring = build_server(cfg.run_dir, self.token, handler=handler, clock=cfg.clock,
                                           on_session=self._on_session)  # fmt: skip
        self.issuer = wiring.issuer

    def _on_session(self, event: SessionEvent) -> None:
        if event.kind == "authenticated" and event.handle is not None and not self.authed.done():
            self.authed.set_result(event.handle)
        elif event.kind == "disconnected":
            self.lost.set()

    def close_unstarted(self) -> None:
        if self.timing is not None:
            self.timing.close()

    async def main(self, body: Body) -> Outcome:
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
                return await self._run(body)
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

    async def _run(self, body: Body) -> Outcome:
        try:
            await self.server.start()
        except RunDirError:
            return Outcome(text.EXIT_BRAIN_RUNNING, stderr=text.BRAIN_RUNNING)
        self.started = True
        path, socket = self.cfg.client, self.server.path
        if path is None or socket is None or not usable(path):
            return Outcome(text.EXIT_NO_CLIENT, stderr=text.CLIENT_MISSING)
        if not trusted_client(path):
            return Outcome(text.EXIT_NO_CLIENT, stderr=text.CLIENT_UNTRUSTED)
        start = self.cfg.clock.monotonic_ns()
        try:
            self.child = start_client(path, self.token, socket, self.cfg.spawn, self.cfg.base_env,
                                      self.cfg.private_app)  # fmt: skip
        except OSError:
            return Outcome(text.EXIT_NO_CLIENT, stderr=text.CLIENT_MISSING)
        exited = asyncio.ensure_future(exit_within(self.child, None))
        try:
            handle = await self._hello(exited)
            ms = max(0, self.cfg.clock.monotonic_ns() - start) / 1e6
            outcome = "ok" if isinstance(handle, SessionHandle) else "error"
            observe_once.record_span(self.timing, "transport", ms, app=self.app, outcome=outcome)
            if not isinstance(handle, SessionHandle):
                return handle
            exited.add_done_callback(lambda _: self.lost.set())
            result = await body(handle.send, self.lost, ms)
            if result.lost and await exit_within(self.child, LOST_GRACE_S) == text.CLIENT_NOT_TRUSTED:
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
        if self.child is not None:
            await reap(self.child)
        await self.server.close()
        if self.timing is not None:
            self.timing.close()
        if self.started:
            with contextlib.suppress(OSError):
                os.rmdir(self.cfg.run_dir)


def emit(cfg: LinkConfig, outcome: Outcome) -> int:
    if outcome.stdout:
        cfg.stdout.write(outcome.stdout)
        cfg.stdout.flush()
    if outcome.stderr:
        cfg.stderr.write(outcome.stderr + "\n")
        cfg.stderr.flush()
    return outcome.code
