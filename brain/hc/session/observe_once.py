"""The protocol half of `hc observe` (F029 Rev 2 item 1): one `observe` out, one `observation` back.

The CLI owns the listener and the child; it hands this module the authenticated session's `send`, the
server's message `Inbox`, and an event that is set when the session is lost (disconnect or child exit).

- The request is built only by `act.observe.build_observe` (through `session.sender.Sender`, F030),
  for the CLI's default agent with the CLI default profile's labels: **Reads only** (Types, Sends and
  Spends stay off), so observe may read and nothing else. `pid` is null: the client resolves the bundle
  id itself and fails closed on several instances.
- Observations for another agent or another bundle id are discarded; the wait ends at budget + grace.
- Reach `ok` prints the element table, fenced as untrusted screen data, plus the walk timings; its header
  names our target, not the client's app name. Any other reach prints one fixed line and exits 4 (the
  neutral off_space line covers several instances: the wire has no field to report them);
  `capability` is never looked at unless reach is `ok`.
- Spans: `observe` runs from sending the request to receiving the observation (`transport` is recorded
  by the CLI through `record_span`). Ids, numbers and the bundle id only.
"""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from pathlib import Path

from hc.core.apps import known_target
from hc.core.clock import Clock
from hc.core.ids import AgentId
from hc.core.refs import AgentRef, AppRef
from hc.core.spans import SpanRecorder
from hc.observe.fence import fence, new_tag
from hc.observe.table import ElementTable, render
from hc.safety.labels import Labels
from hc.safety.private_mode import PRIVATE
from hc.session import observe_text as text
from hc.session.sender import Refused, Sender
from hc.telemetry.timing import TimingLog, default_dir
from hc.wire.codec import Message, Observation

OBSERVE_AGENT = AgentRef(id=AgentId("agt_cli"), name="cli")
OBSERVE_LABELS = Labels(agent=OBSERVE_AGENT, reads=True)  # the CLI default profile for observe: Reads only
BUDGET_MS = 250
REPLY_GRACE_S = 2.0
INBOX_MAX = 16

Send = Callable[[Message], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class Target:
    name: str  # ours (known-apps table or the bundle id typed), never the client's
    bundle_id: str


@dataclass(frozen=True, slots=True)
class Outcome:
    code: int
    stdout: str = ""
    stderr: str = ""
    lost: bool = False  # the session ended while waiting (the CLI then checks the child's exit code)


def _never() -> bool:
    return False


class Inbox:
    """The server's message handler: keeps observations only, at most INBOX_MAX (the rest are dropped).
    Once `stopped()` (the run's StopSwitch, F034) says so, every new observation is dropped."""

    def __init__(self, stopped: Callable[[], bool] = _never) -> None:
        self._queue: asyncio.Queue[Observation] = asyncio.Queue(INBOX_MAX)
        self._stopped = stopped

    async def handle(self, message: Message) -> None:
        if isinstance(message, Observation) and not self._stopped():
            with contextlib.suppress(asyncio.QueueFull):
                self._queue.put_nowait(message)

    async def get(self) -> Observation:
        return await self._queue.get()

    def size(self) -> int:
        return self._queue.qsize()


def resolve_target(arg: str) -> Target | Outcome:
    found = known_target(arg)
    if found is None:
        return Outcome(text.EXIT_USAGE, stderr=text.unknown_app(arg))
    return Target(name=found.name, bundle_id=found.bundle_id)


def default_timing_dir() -> Path:
    return default_dir()


def fence_tag() -> str:
    """A fresh per-run tag for the screen-data fence."""
    return new_tag()


def open_timing(directory: Path | None, clock: Clock) -> TimingLog | None:
    return None if directory is None else TimingLog(directory, clock)


def record_span(timing: SpanRecorder | None, span: str, ms: float, *, app: str, outcome: str,
                agent: AgentRef = OBSERVE_AGENT) -> None:  # fmt: skip
    if timing is not None:
        timing.span(agent=agent.id, span=span, ms=ms, app=app, outcome=outcome)


def _ms(clock: Clock, start_ns: int) -> float:
    return max(0, clock.monotonic_ns() - start_ns) / 1e6


async def _receive(inbox: Inbox, target: Target, lost: asyncio.Event, timeout_s: float,
                   agent: AgentRef = OBSERVE_AGENT) -> Observation | None:  # fmt: skip
    """The first observation for our agent and bundle; None when the session is lost. TimeoutError past
    the deadline."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    gone = asyncio.ensure_future(lost.wait())
    got: asyncio.Future[Observation] | None = None
    try:
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise TimeoutError
            got = asyncio.ensure_future(inbox.get())
            done, _ = await asyncio.wait({got, gone}, timeout=remaining, return_when=asyncio.FIRST_COMPLETED)
            if got not in done:
                got.cancel()
                if gone in done:
                    return None
                raise TimeoutError
            message = got.result()
            if message.agent == str(agent.id) and message.body.app.bundle_id == target.bundle_id:
                return message
    finally:
        gone.cancel()
        if got is not None:
            got.cancel()  # a cancelled wait (e.g. Ctrl-C) must not leave a pending get behind


async def fetch_observation(
    sender: Sender,
    target: Target,
    inbox: Inbox,
    lost: asyncio.Event,
    *,
    labels: Labels,
    clock: Clock,
    timing: SpanRecorder | None,
    budget_ms: int = BUDGET_MS,
    grace_s: float = REPLY_GRACE_S,
    agent: AgentRef = OBSERVE_AGENT,
) -> tuple[Observation, float] | Outcome:
    """Send one observe (built through the sender only) and wait for its observation: (observation, ms),
    or the fixed outcome for Reads off, Private mode (exit 14), a timeout or a lost session. Reach is the
    caller's to check."""
    app = AppRef(bundle_id=target.bundle_id, pid=None, name=target.name)
    request = sender.build_observe(agent, app, labels, budget_ms=budget_ms, ts_ns=clock.monotonic_ns())
    if isinstance(request, Refused):
        if request.rule_id == PRIVATE:  # nothing built, nothing sent (F042)
            private = sender.private_app or ""
            return Outcome(text.EXIT_PRIVATE, stderr=text.private_refused(private, target.name))
        return Outcome(text.EXIT_USAGE, stderr=text.READS_OFF)
    start = clock.monotonic_ns()
    try:
        await sender.send(request)
        observation = await _receive(inbox, target, lost, budget_ms / 1000 + grace_s, agent)
    except TimeoutError:
        record_span(
            timing, "observe", _ms(clock, start), app=target.bundle_id, outcome="timeout", agent=agent
        )
        return Outcome(text.EXIT_NO_OBSERVATION, stderr=text.NO_OBSERVATION)
    except Exception:  # NotConnected or a closed transport: the session is gone
        observation = None
    if observation is None:
        record_span(timing, "observe", _ms(clock, start), app=target.bundle_id, outcome="error", agent=agent)
        return Outcome(text.EXIT_NO_OBSERVATION, stderr=text.DISCONNECTED, lost=True)
    observe_ms = _ms(clock, start)
    record_span(timing, "observe", observe_ms, app=target.bundle_id, outcome="ok", agent=agent)
    return observation, observe_ms


async def observe_once(
    send: Send,
    target: Target,
    inbox: Inbox,
    lost: asyncio.Event,
    *,
    clock: Clock,
    timing: SpanRecorder | None,
    tag: str,
    transport_ms: float,
    budget_ms: int = BUDGET_MS,
    grace_s: float = REPLY_GRACE_S,
) -> Outcome:
    got = await fetch_observation(Sender(send), target, inbox, lost, labels=OBSERVE_LABELS, clock=clock,
                                  timing=timing, budget_ms=budget_ms, grace_s=grace_s)  # fmt: skip
    if isinstance(got, Outcome):
        return got
    observation, observe_ms = got
    body = observation.body
    if body.reach != "ok":
        return Outcome(text.EXIT_UNREACHABLE, stderr=text.reach_line(body.reach, target.name))
    # The header names the brain's own target, never the client-supplied app name.
    table = replace(ElementTable.from_observation(body), app_name=target.name)
    table_text = fence("screen", render(table), tag=tag)
    timings = (f"walk {body.walk_us / 1000:.1f} ms (client) · observe {observe_ms:.1f} ms · "
               f"transport {transport_ms:.1f} ms\n")  # fmt: skip
    return Outcome(text.EXIT_OK, stdout=table_text + timings)
