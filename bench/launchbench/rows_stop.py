"""F139 rows stop_handled and stop_drained: the brain side of a stop, on fakes (wall clock).

Per sample: a Session on a StopSwitch, a turn running through `run_tracked` whose provider has sent one line
and then stalls (stream open), and a wire `stop` from the session agent handed to the session Router.
- stop_handled: the `ms` of the router's own `stop` span (the timing log's number, on a SystemClock);
- stop_drained: from just before `router.handle` until `switch.drained()` returns.
Counts: chunks pulled after the stop, events printed after it, turns still running, streams closed.
The client's HCStop path (F031/F035) isn't measured here.
"""

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Callable
from typing import Any

from e2e.support import fixture
from hc.core.clock import FakeClock, SystemClock
from hc.providers.base import Chunk, ProviderRequest
from hc.session.observe_once import Inbox
from hc.session.router import Router
from hc.session.run_once import RunSettings, TurnIO, run_turn
from hc.session.session import Session
from hc.session.stop import StopSwitch, run_tracked
from hc.wire.codec import Stop, parse
from launchbench import stats
from launchbench.rows import NOTES
from unit.session.run_support import NOTES as NOTES_APP
from unit.session.run_support import FakeLink, Spans, observation

type ProviderFactory = Callable[[], Any]  # stream(request), plus `pulls`, `waiting` and `closed`
WAIT_S = 5.0
COUNTED = ("chunks_after_stop", "events_after_stop", "running_after", "closed", "acts")


class StalledProvider:
    """One line, then a wait that only a cancel or close ends. `waiting` turns true once the turn has asked
    for the next chunk, so the stop always lands mid-stream (a FakeProvider Stall gives no such signal)."""

    name = "fake"
    url_hash = None

    def __init__(self) -> None:
        self.pulls = 0
        self.waiting = False
        self.closed = False

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        try:
            self.pulls += 1
            yield Chunk(0, 'say "working"\n')
            self.waiting = True
            await asyncio.Event().wait()
        finally:
            self.closed = True


def stalled_provider() -> StalledProvider:
    return StalledProvider()


def stop_message() -> Stop:
    message = parse(json.dumps(fixture("stop--gesture")))
    assert isinstance(message, Stop)
    return message


async def _until(check: Callable[[], bool]) -> None:
    async with asyncio.timeout(WAIT_S):
        while not check():
            await asyncio.sleep(0)


async def one(make_provider: ProviderFactory = stalled_provider) -> dict[str, Any]:
    switch, out, spans, sent = StopSwitch(), [], Spans(), []  # type: StopSwitch, list[str], Spans, list[Any]
    session = Session(target=NOTES_APP, self_bundle_ids=frozenset(), emit=out.append, clock=FakeClock(),
                      ui_language="en", stop=switch)  # fmt: skip
    link, provider = FakeLink(observation()), make_provider()
    io = TurnIO(send=link.send, inbox=link.inbox, lost=link.lost, clock=FakeClock(), timing=None,
                out=out.append, err=out.append)  # fmt: skip
    settings = RunSettings(provider=provider, model="fake-model", reply_grace_s=0.5)
    turn = asyncio.ensure_future(
        run_tracked(switch, session.agent.id, run_turn(session, "Bench", io, settings))
    )
    await _until(lambda: provider.waiting or turn.done())

    if turn.done():
        raise RuntimeError("stop row: the turn ended before the stop (the provider must stay open)")
    pulls, printed = provider.pulls, len(out)

    async def send(message: Any) -> None:
        sent.append(message)

    router = Router(Inbox(stopped=switch.is_stopped), switch, clock=SystemClock())
    router.bind(send, spans)
    start = time.perf_counter_ns()
    await router.handle(stop_message())
    await switch.drained()
    drained_ms = (time.perf_counter_ns() - start) / 1e6
    await asyncio.wait({turn}, timeout=WAIT_S)
    handled = [row["ms"] for row in spans.rows if row.get("span") == "stop"]
    return {"handled_ms": handled[0] if handled else None, "drained_ms": drained_ms,
            "chunks_after_stop": provider.pulls - pulls, "events_after_stop": _events(out[printed:]),
            "running_after": 0 if turn.done() else 1, "closed": int(bool(getattr(provider, "closed", False))),
            "acts": link.types().count("act")}  # fmt: skip


def _events(lines: list[str]) -> int:
    """Planned, denied or ready events among printed lines (human lines and JSON records)."""
    human = sum(1 for line in lines if line.startswith(("planned:", "denied:", "ready:")))
    records = sum(1 for line in lines if line.startswith("{") and _event(line) in EVENTS)
    return human + records


EVENTS = ("planned", "denied", "ready")


def _event(line: str) -> object:
    try:
        record = json.loads(line)
    except ValueError:
        return None
    return record.get("event") if isinstance(record, dict) else None


async def measure(
    *, samples: int, runs: int, make_provider: ProviderFactory = stalled_provider
) -> dict[str, dict[str, Any]]:
    all_runs = [[await one(make_provider) for _ in range(samples)] for _ in range(runs)]
    counts = {key: sum(s[key] for run in all_runs for s in run)
              for key in COUNTED}  # fmt: skip
    counts["samples"] = samples * runs
    out = {}
    for row, key in (("stop_handled", "handled_ms"), ("stop_drained", "drained_ms")):
        values = [[float(s[key]) for s in run if s[key] is not None] for run in all_runs]
        if not all(values):
            raise RuntimeError(f"{row}: no stop span recorded")
        best, p50s = stats.best_of(values)
        spread = stats.spread_note(p50s) if runs > 1 else None
        note = NOTES["stop_handled" if row == "stop_handled" else "stop_drained"]
        out[row] = {"status": "ok", **stats.summary(best), "run_p50s": p50s, "counts": dict(counts),
                    "note": note + (f"; {spread}" if spread else "")}  # fmt: skip
    return out
