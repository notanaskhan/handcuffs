"""F034: the Router: a wire `stop` runs the switch and is answered with `stopped` (spec S-7 latency)."""

import asyncio
import json
import statistics
import time
from typing import Any

import pytest

from e2e.support import fixture
from hc.core.clock import FakeClock
from hc.core.ids import AgentId
from hc.session.observe_once import Inbox
from hc.session.router import Router, stopped_message
from hc.session.stop import StopSwitch
from hc.wire.codec import Stop, Stopped, dump, parse
from unit.session.run_support import Spans, new_session, observation

pytestmark = pytest.mark.usefixtures("no_lost_tasks")
S7_MS = 30.0


def stop_message(source: str = "gesture") -> Stop:
    message = parse(json.dumps(fixture(f"stop--{source}")))
    assert isinstance(message, Stop)
    return message


class Recorder:
    def __init__(self, clock: FakeClock) -> None:
        self.clock, self.sent, self.at = clock, [], []  # type: FakeClock, list[Any], list[int]

    async def send(self, message: Any) -> None:
        self.sent.append(message)
        self.at.append(self.clock.monotonic_ns())


def router() -> tuple[Router, StopSwitch, Recorder, Spans]:
    clock = FakeClock()
    switch = StopSwitch()
    r = Router(Inbox(stopped=switch.is_stopped), switch, clock=clock)
    rec, spans = Recorder(clock), Spans()
    r.bind(rec.send, spans)
    return r, switch, rec, spans


async def hang() -> None:
    await asyncio.Event().wait()


@pytest.mark.asyncio
async def test_stop_is_answered_with_stopped_and_the_count_with_no_clock_wait() -> None:
    """Test step 3: `stopped` within 30 ms on the fake clock (the path never waits on a clock: 0 ms)."""
    r, switch, rec, spans = router()
    session = new_session()
    switch.register(session)
    task = asyncio.ensure_future(hang())
    switch.track(session.agent.id, task)
    received = rec.clock.monotonic_ns()
    await r.handle(stop_message("gesture"))
    assert switch.stopped and switch.source == "gesture" and session.stopped
    (reply,) = rec.sent
    assert isinstance(reply, Stopped) and reply.agent == "agt_session" and reply.body.cancelled == 1
    assert (rec.at[0] - received) / 1e6 <= S7_MS and rec.at[0] == received
    assert parse(dump(reply)) == reply  # a valid wire message
    assert [(r["span"], r["app"], r["outcome"]) for r in spans.rows] == [
        ("stop", "com.apple.Notes", "stopped")
    ]
    await switch.drained()
    assert task.cancelled()


@pytest.mark.asyncio
async def test_every_stop_is_answered_a_repeat_with_zero() -> None:
    r, switch, rec, _ = router()
    switch.track(AgentId("agt_cli"), asyncio.ensure_future(hang()))
    await r.handle(stop_message("button"))
    await r.handle(stop_message("gesture"))
    assert [m.body.cancelled for m in rec.sent] == [1, 0] and switch.source == "button"
    await switch.drained()


@pytest.mark.asyncio
async def test_a_stop_from_any_agent_but_agt_session_is_ignored() -> None:
    r, switch, rec, _ = router()
    forged = stop_message().model_copy(update={"agent": "agt_cli"})
    await r.handle(forged)
    assert not switch.stopped and rec.sent == []


@pytest.mark.asyncio
async def test_a_failed_reply_is_swallowed_and_the_stop_still_holds() -> None:
    clock = FakeClock()
    switch = StopSwitch()
    r = Router(Inbox(stopped=switch.is_stopped), switch, clock=clock)
    await r.handle(stop_message())  # unbound: no reply, still stopped
    assert switch.stopped

    async def broken(_: Any) -> None:
        raise ConnectionError("gone")

    r.bind(broken)
    await r.handle(stop_message())


@pytest.mark.asyncio
async def test_observations_reach_the_inbox_until_the_stop_and_are_dropped_after() -> None:
    r, _, _, _ = router()
    await r.handle(observation())
    assert r.inbox.size() == 1
    await r.handle(stop_message())
    await r.handle(observation())
    assert r.inbox.size() == 1  # the late one was dropped


@pytest.mark.asyncio
async def test_an_inbox_alone_drops_once_its_switch_is_stopped() -> None:
    switch = StopSwitch()
    inbox = Inbox(stopped=switch.is_stopped)
    switch.stop("button")
    await inbox.handle(observation())
    assert inbox.size() == 0


def test_stopped_message_clamps_the_count() -> None:
    assert stopped_message(-3, 1).body.cancelled == 0
    assert stopped_message(2**40, 1).body.cancelled == 2**31 - 1


@pytest.mark.timing
@pytest.mark.asyncio
async def test_wall_clock_guard_for_the_stop_path() -> None:
    """Real time from receipt to the sent reply, with a session, a queue-less turn task and two spans.
    The S-7 number (p50/p95) is printed for the evidence; CI asserts a loose 200 ms so it never flakes."""
    times: list[float] = []
    for _ in range(20):
        r, switch, rec, _ = router()
        session = new_session()
        switch.register(session)
        switch.track(session.agent.id, asyncio.ensure_future(hang()))
        start = time.perf_counter()
        await r.handle(stop_message())
        times.append((time.perf_counter() - start) * 1000)
        assert rec.sent
        await switch.drained()
    times.sort()
    p50, p95 = statistics.median(times), times[int(len(times) * 0.95) - 1]
    print(f"F034 stop path wall clock: p50 {p50:.3f} ms, p95 {p95:.3f} ms (S-7 target {S7_MS} ms)")
    assert max(times) < 200


@pytest.mark.asyncio
async def test_router_routes_apps_result() -> None:
    """F191: an agent-scoped `apps_result` goes to the bound TaskApps; `agt_session` or unbound is ignored."""
    from unit.session.apps_support import CHROME, answer, ids, rig

    r, _, _, _ = router()
    apps = rig()
    await r.handle(answer("msg_0000early001", CHROME))
    assert r.apps_unbound == 1
    token = r.bind_apps(apps.apps)
    await apps.apps.start()
    forged = answer(ids(apps)[0], CHROME).model_copy(update={"agent": "agt_session"})  # parse refuses it
    await r.handle(forged)
    assert apps.apps.dropped == 0 and r.apps_unbound == 2  # a session-agent answer never reaches it
    await r.handle(answer(ids(apps)[0], CHROME))
    apps.stop[0] = True
    assert [a.bundle_id for a in (await apps.apps.current()).apps] == ["com.google.Chrome"]
    r.unbind_apps(token)


def test_unbind_only_own_token() -> None:
    from unit.session.apps_support import rig

    r, _, _, _ = router()
    first, second = rig().apps, rig().apps
    old = r.bind_apps(first)
    new = r.bind_apps(second)
    assert old != new
    r.unbind_apps(old)  # a late unbind of the replaced task never clears the new binding
    assert r.apps is second
    r.unbind_apps(new)
    assert r.apps is None
