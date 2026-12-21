"""The task's app catalog on the brain side (F191, plan § 5.6 step 1, ADR 0061; docs/sprints/F191.md D12,
Rev 1 R3-R5). One `TaskApps` per task.

- `start()`: once, at task start, right after the target claim; writes one `apps` through the session's Sender
  (the one choke) and never waits for the answer, so the first observe is never delayed. Skipped (nothing
  written) when stopped, in Private mode (the Sender refuses) or when the client's hello doesn't list
  `apps_result` (or its minor is below 12). A send failure is logged by exception type only and the task goes
  on without a catalog.
- `current()`: waits for the newest request's answer for what is left of WAIT_S from its send (in SLICE_S
  steps, so a stop ends the wait within one slice), then returns the snapshot, or `AppCatalog.only(target)`.
- `refresh()`: at most once per task (F192 calls it on a launch name miss): sends again and waits like
  `current()`; later calls return the snapshot without sending.
- `deliver()`: the Router's synchronous call. Only this task's agent and its own request ids count; the
  first answer per request id settles it (a later one is `dup`); an answer to an older request once a newer
  one was sent is `stale`. Only a valid `listed` answer to the newest request replaces the snapshot; a
  refusal, an invalid body or a timeout keeps the previous one. A late answer (after its wait ended) still
  counts if nothing settled that request yet.
Spans: one `apps` span per settled request (counts, `truncated`, outcome listed / refused / invalid /
timeout / skipped), never a name. Nothing here logs a name or a bundle id. The catalog never reaches the gate
in F191 (F192 wires it) nor any prompt (F193 keeps that rule).
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Iterator
from typing import Any, Protocol

from hc.act.observe import Refused
from hc.core.catalog import AppCatalog
from hc.core.clock import Clock
from hc.core.refs import AgentRef, AppRef
from hc.core.spans import SpanRecorder
from hc.session.sender import Sender
from hc.wire.codec import AppsResult

log = logging.getLogger("hc.session.task_apps")
WAIT_S = 0.3
SLICE_S = 0.01
MAX_SLICES = round(WAIT_S / SLICE_S) + 1  # bounds a wait even when the clock doesn't move
MAX_REQUESTS = 2  # start + one refresh
MIN_MINOR = 12
Sleep = Callable[[float], Awaitable[None]]


class PeerHello(Protocol):
    @property
    def minor(self) -> int: ...

    @property
    def types(self) -> frozenset[str]: ...


class Binder(Protocol):
    def bind_apps(self, apps: TaskApps) -> int: ...

    def unbind_apps(self, token: int) -> None: ...


class TaskApps:
    def __init__(self, *, agent: AgentRef, target: AppRef, sender: Sender, peer: PeerHello | None,
                 stopped: Callable[[], bool], clock: Clock, sleep: Sleep = asyncio.sleep,
                 timing: SpanRecorder | None = None) -> None:  # fmt: skip
        self._agent, self._target, self._sender = agent, target, sender
        self._able = peer is not None and peer.minor >= MIN_MINOR and "apps_result" in peer.types
        self._stopped, self._clock, self._sleep, self._timing = stopped, clock, sleep, timing
        self._sent: dict[str, int] = {}  # request id -> send time (ns), at most MAX_REQUESTS
        self._wake: dict[str, asyncio.Future[None]] = {}  # set when that request is answered
        self._answered: set[str] = set()
        self._timed_out: set[str] = set()
        self._newest: str | None = None
        self._snapshot: AppCatalog | None = None
        self._started = self._refreshed = False
        self.dropped = self.dup = self.stale = 0  # counts only, never content

    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        await self._request()

    async def refresh(self) -> AppCatalog:
        if not self._refreshed and self._started:
            self._refreshed = True
            await self._request()
        return await self.current()

    async def current(self) -> AppCatalog:
        newest = self._newest
        if newest is not None and newest not in self._answered:
            wake = self._wake[newest]
            for _ in range(MAX_SLICES):
                left = WAIT_S - (self._clock.monotonic_ns() - self._sent[newest]) / 1e9
                if wake.done() or self._stopped() or left <= 0:
                    break
                sleeper = asyncio.ensure_future(self._sleep(min(SLICE_S, left)))
                try:
                    await asyncio.wait({wake, sleeper}, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    sleeper.cancel()
            if newest not in self._answered and newest not in self._timed_out and not self._stopped():
                self._timed_out.add(newest)  # a late answer still counts; the span says the wait ended
                self._span(newest, "timeout")
        return self._snapshot if self._snapshot is not None else AppCatalog.only(self._target)

    def deliver(self, message: AppsResult) -> None:
        """The Router's call (synchronous, never raises)."""
        reply_to = message.body.reply_to
        if message.agent != self._agent.id or reply_to not in self._sent:
            self.dropped += 1
            return
        if reply_to in self._answered:
            self.dup += 1
            return
        self._answered.add(reply_to)
        if reply_to != self._newest:  # a newer request went out: only its answer may count
            self.stale += 1
            return
        if message.body.status != "listed":
            self._answer(reply_to, "refused")
            return
        try:
            catalog = AppCatalog.from_result(message.body)
        except ValueError:
            self._answer(reply_to, "invalid")
            return
        self._snapshot = catalog
        self._answer(reply_to, "listed", count=len(catalog.apps), truncated=catalog.truncated)

    async def _request(self) -> None:
        if self._stopped() or not self._able or len(self._sent) >= MAX_REQUESTS:
            return
        request = self._sender.build_apps(self._agent, ts_ns=self._clock.monotonic_ns())
        if isinstance(request, Refused):
            return  # Private mode: never listed
        self._sent[request.id] = self._clock.monotonic_ns()
        self._wake[request.id] = asyncio.get_running_loop().create_future()
        self._newest = request.id  # before the send: an answer delivered inside it is kept
        try:
            await self._sender.send(request)
        except Exception as err:  # NotConnected or a closed transport: the task goes on without a catalog
            log.warning("apps not sent: %s", type(err).__name__)
            self._answered.add(request.id)  # nothing will answer it: no wait
            self._span(request.id, "skipped")

    def _answer(
        self, request: str, outcome: str, *, count: int | None = None, truncated: bool | None = None
    ) -> None:
        wake = self._wake[request]
        if not wake.done():
            wake.set_result(None)
        self._span(request, outcome, count=count, truncated=truncated)

    def _span(
        self, request: str, outcome: str, *, count: int | None = None, truncated: bool | None = None
    ) -> None:
        if self._timing is None:
            return
        ms = max(0, self._clock.monotonic_ns() - self._sent[request]) / 1e6
        with contextlib.suppress(Exception):  # a span never breaks the task
            self._timing.span(agent=self._agent.id, span="apps", ms=ms, app=self._target.bundle_id,
                              outcome=outcome, apps=count, truncated=truncated)  # fmt: skip


def for_session(session: Any, send: Any, peer: PeerHello | None, *, clock: Clock,
                timing: SpanRecorder | None) -> TaskApps:  # fmt: skip
    """The task's TaskApps on the session's own Sender, agent, target and stop flag."""
    return TaskApps(agent=session.agent, target=session.target, sender=session.sender(send), peer=peer,
                    stopped=session.is_stopped, clock=clock, timing=timing)  # fmt: skip


@contextlib.contextmanager
def bound(router: Binder, apps: TaskApps) -> Iterator[TaskApps]:
    """Binds the router to this task's TaskApps for the task's life (Rev 1 R3); the unbind is token-checked,
    so a replaced task's late unbind never clears the next task's binding."""
    token = router.bind_apps(apps)
    try:
        yield apps
    finally:
        router.unbind_apps(token)
