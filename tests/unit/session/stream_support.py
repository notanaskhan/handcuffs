"""F066 test support: a planner whose chunks the test releases one by one on a fake clock, held act results,
and a runner that starts `run_turn` as a task so a test can interleave with it (docs/sprints/F066.md § 4).

Offline: no network, no client, no model. The rig's FakeClock is shared by the session, the ActSender and
the turn's TurnIO, so every timestamp in a test is on one clock that moves only when the test moves it.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from typing import Any

from hc.core.clock import FakeClock
from hc.providers.base import Chunk, ProviderError, ProviderRequest
from hc.session.run_once import RunSettings, TurnIO, run_turn
from hc.session.session import Session
from unit.session.run_support import FakeLink, Spans, new_session, observation
from unit.session.step_support import NO_REPLY, LiveRun, live_rig, result

MS = 1_000_000
_END = object()


class Gated:
    """A provider that yields only what the test released, in order. `waiting` is True while the stream sits
    on the test's queue (the reader asked for more); `closed` once its generator was closed."""

    name = "fake"
    url_hash = None

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.queue: asyncio.Queue[Any] = asyncio.Queue()
        self.requests: list[ProviderRequest] = []
        self.yielded: list[tuple[int, int]] = []  # (seq, clock ns) per chunk handed to the reader
        self.waiting = False
        self.closed = False
        self.ignore_cancel_s = 0.0  # > 0: a cancel is held off this long (a provider slow to close)
        self.late_error: BaseException | None = None  # raised once the held-off cancel is over
        self._seq = 0

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        self.requests.append(request)
        self._seq = 0  # each planner request is its own stream (a re-plan starts again at chunk 0)
        try:
            while True:
                self.waiting = True
                try:
                    item = await self.queue.get()
                except asyncio.CancelledError:
                    if self.ignore_cancel_s:
                        await _shielded_sleep(self.ignore_cancel_s)
                        if self.late_error is not None:
                            raise self.late_error from None
                    raise
                finally:
                    self.waiting = False
                if item is _END:
                    return
                if isinstance(item, BaseException):
                    raise item
                self.yielded.append((item.seq, self.clock.monotonic_ns()))
                yield item
        finally:
            self.closed = True

    def chunk(self, text: str, *, truncated: bool = False, seq: int | None = None) -> None:
        self.queue.put_nowait(Chunk(self._seq if seq is None else seq, text, truncated=truncated))
        if seq is None:
            self._seq += 1

    def fail(self, message: str = "model went away") -> None:
        self.queue.put_nowait(ProviderError(message))

    def end(self) -> None:
        self.queue.put_nowait(_END)


async def _shielded_sleep(seconds: float) -> None:
    loop = asyncio.get_running_loop()
    done = loop.create_future()
    loop.call_later(seconds, lambda: done.done() or done.set_result(None))
    while not done.done():
        try:
            await asyncio.shield(done)
        except asyncio.CancelledError:
            continue


async def until(cond: Callable[[], bool], limit_s: float = 2.0) -> None:
    """Spin the loop until `cond()` holds; fail after `limit_s` of real time."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + limit_s
    while not cond():
        assert loop.time() < deadline, "condition never held"
        await asyncio.sleep(0.001)


async def settle(rounds: int = 50) -> None:
    """Let every ready task run for a while (a negative check: nothing else should happen)."""
    for _ in range(rounds):
        await asyncio.sleep(0)


@dataclass
class Running:
    task: asyncio.Task[Any]
    session: Session
    link: Any
    provider: Any
    clock: FakeClock
    out: list[str]
    err: list[str]
    spans: Spans
    t0: int

    def at(self, ms: float) -> None:
        """Move the shared clock to t0 + ms (never back)."""
        target = self.t0 + int(ms * MS)
        now = self.clock.monotonic_ns()
        assert target >= now, "the clock never moves back"
        self.clock.advance(target - now)

    def now_ms(self) -> float:
        return (self.clock.monotonic_ns() - self.t0) / MS

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.out if line.startswith("{")]

    def events(self, kind: str) -> list[dict[str, Any]]:
        return [r for r in self.records() if r.get("event") == kind]

    def acts(self) -> list[Any]:
        return [m for m in self.link.sent if getattr(m, "type", None) == "act"]

    def humans(self) -> list[str]:
        return [line for line in self.out if not line.startswith("{")]

    async def outcome(self, limit_s: float = 5.0) -> Any:
        got = await asyncio.wait_for(self.task, limit_s)
        if got.stderr:
            self.err.append(got.stderr)
        return got


def live(*, act_timeout_s: float = 5.0, held: bool = True) -> LiveRun:
    """The armed Live rig; `held`: no act gets an answer until the test calls `answer`."""
    run = live_rig(act_timeout_s=act_timeout_s, results=[NO_REPLY] * 64 if held else ())
    return run


def answer(r: Running, index: int, status: str = "verified", reason: str | None = None) -> None:
    """Deliver act number `index`'s result (the client answered)."""
    act = r.acts()[index]
    sender = r.session.acts
    assert sender is not None
    sender.results.deliver(result(act, status, reason))


def start(provider: Any, *, rig: LiveRun | None = None, session: Session | None = None,
          confirm: Any = None, grace: float = 0.2) -> Running:  # fmt: skip
    """Start one `hc run` turn as a task: on the Live rig when given, else a Rehearsal session."""
    if rig is not None:
        session, link, spans, out = rig.session, rig.link, rig.spans, rig.printed
    else:
        session = session or new_session()
        link, spans, out = FakeLink(observation()), Spans(), session.printed  # type: ignore[attr-defined]
    clock = session._clock
    assert isinstance(clock, FakeClock)
    err: list[str] = []
    io = TurnIO(send=link.send, inbox=link.inbox, lost=link.lost, clock=clock, timing=spans, out=out.append,
                err=err.append, confirm=confirm)  # fmt: skip
    settings = RunSettings(loop=False, provider=provider, model="fake-model", reply_grace_s=grace)
    task = asyncio.ensure_future(run_turn(session, "Do the thing", io, settings))
    return Running(task, session, link, provider, clock, out, err, spans, clock.monotonic_ns())
