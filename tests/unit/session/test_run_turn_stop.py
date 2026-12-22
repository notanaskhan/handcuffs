"""F034: a stop during a turn (test steps 1 and 4, and the run_once check points)."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import AgentId
from hc.core.refs import AgentRef, AppRef
from hc.providers.fake import FakeProvider, Stall, Text
from hc.session import run_text as text
from hc.session.observe_once import Outcome
from hc.session.run_once import RunSettings, TurnIO, run_turn
from hc.session.session import Session
from hc.session.stop import StopSwitch, run_tracked
from unit.session.run_support import NOTES, FakeLink, Spans, observation

pytestmark = pytest.mark.usefixtures("no_lost_tasks")
TWENTY = [Text(f'say "line {i}"\n', delay_s=0.01) for i in range(1, 21)]


def session_on(switch: StopSwitch, out: list[str], *, agent: AgentRef | None = None,
               target: AppRef = NOTES) -> Session:  # fmt: skip
    kw: dict[str, Any] = {} if agent is None else {"agent": agent}
    return Session(target=target, self_bundle_ids=frozenset(), emit=out.append, clock=FakeClock(),
                   ui_language="en", stop=switch, **kw)  # fmt: skip


def io_for(link: FakeLink, out: list[str], spans: Spans | None = None) -> TurnIO:
    return TurnIO(send=link.send, inbox=link.inbox, lost=link.lost, clock=FakeClock(), timing=spans,
                  out=out.append, err=out.append)  # fmt: skip


def settings(provider: Any) -> RunSettings:
    return RunSettings(loop=False, provider=provider, model="fake-model", reply_grace_s=0.5)


def stop_before_chunk(
    switch: StopSwitch, n: int, source: str = "gesture"
) -> Callable[[float], Awaitable[None]]:
    """A fake sleep for FakeProvider: the stop lands right before chunk `n` (after chunk n-1 was fed)."""
    calls = [0]

    async def sleep(_: float) -> None:
        calls[0] += 1
        if calls[0] == n:
            switch.stop(source)
        await asyncio.sleep(0)

    return sleep


def events(out: list[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in out if line.startswith("{")]


@pytest.mark.parametrize("tracked", [True, False])
@pytest.mark.asyncio
async def test_stop_after_line_3_of_20_gives_no_event_for_lines_4_on_and_no_act(tracked: bool) -> None:
    """Test step 1. Tracked: the stop cancels the turn and the stream is aclosed mid-way. Untracked: the check
    after the next line closes the stream. F066: lines 1-3 may run as they arrive (streaming dispatch), so the
    check is that nothing of lines 4 on is planned and nothing is sent."""
    switch, out = StopSwitch(), []
    session = session_on(switch, out)
    provider = FakeProvider(TWENTY, sleep=stop_before_chunk(switch, 4))
    link = FakeLink(observation())
    work = run_turn(session, "Say twenty things", io_for(link, out), settings(provider))
    got: Outcome = await (run_tracked(switch, session.agent.id, work) if tracked else work)
    assert (got.code, got.stderr) == (15, text.STOPPED)
    ran = [e["line_no"] for e in events(out) if e["event"] in ("planned", "denied", "ready")]
    assert set(ran) <= {1, 2, 3} and len(ran) == len(set(ran))  # F066 security L1: only lines 1-3, once each
    assert len([line for line in out if line.startswith(("planned:", "ready:"))]) <= 3
    assert link.types() == ["observe"]  # no act was ever sent
    assert provider.closed
    assert 3 <= provider.pulls < 20  # F066: the reader runs on until the turn's close cancels it
    assert session.claims.holder(NOTES.bundle_id) is None


@pytest.mark.asyncio
async def test_a_stop_during_a_line_leaves_every_later_line_unsubmitted() -> None:
    """The check before every queued line (the streaming-dispatch shape: B-14 / F066)."""
    switch, out = StopSwitch(), []
    session = session_on(switch, out)
    submitted: list[Any] = []
    real = session.submit

    async def submit(action: Any) -> Any:
        submitted.append(action)
        if len(submitted) == 3:
            switch.stop("gesture")
        return await real(action)

    session.submit = submit  # type: ignore[method-assign]
    provider = FakeProvider([Text(t.text) for t in TWENTY])
    got = await run_turn(
        session, "Say twenty things", io_for(FakeLink(observation()), out), settings(provider)
    )
    assert got.code == 15 and len(submitted) == 3
    planned = [e for e in events(out) if e["event"] == "planned"]
    assert len(planned) == 2  # lines 1-2; line 3 is refused (deny.stopped) and 4-20 never submitted


@pytest.mark.asyncio
async def test_a_stop_before_the_turn_claims_nothing_sends_nothing_and_asks_no_model() -> None:
    switch, out = StopSwitch(), []
    session = session_on(switch, out)
    claimed: list[int] = []
    session.claim_target = lambda: claimed.append(1)  # type: ignore[method-assign,assignment,func-returns-value]
    provider = FakeProvider(TWENTY)
    switch.stop("button")
    link = FakeLink(observation())
    got = await run_turn(session, "Say twenty things", io_for(link, out), settings(provider))
    assert got.code == 15 and claimed == [] and link.sent == [] and provider.pulls == 0


@pytest.mark.asyncio
async def test_a_stop_while_the_observation_is_on_its_way_builds_no_prompt_and_asks_no_model() -> None:
    switch, out = StopSwitch(), []
    session = session_on(switch, out)
    provider = FakeProvider(TWENTY)
    link = FakeLink(observation())
    real = link.send

    async def send(message: Any) -> None:
        switch.stop("gesture")  # lands while the observe is out
        await real(message)

    link.send = send  # type: ignore[method-assign]
    got = await run_turn(session, "Say twenty things", io_for(link, out), settings(provider))
    assert got.code == 15 and provider.pulls == 0 and not any("observed" in line for line in out)


@pytest.mark.asyncio
async def test_a_tracked_stop_cancels_the_observe_wait() -> None:
    switch, out = StopSwitch(), []
    session = session_on(switch, out)
    link = FakeLink(None)  # never answers
    work = run_turn(session, "Say twenty things", io_for(link, out), settings(FakeProvider(TWENTY)))
    runner = asyncio.ensure_future(run_tracked(switch, session.agent.id, work))
    for _ in range(20):
        await asyncio.sleep(0)
    assert link.types() == ["observe"]
    assert switch.stop("gesture").cancelled == 1
    got = await asyncio.wait_for(runner, 2)
    assert got.code == 15 and session.claims.holder(NOTES.bundle_id) is None


@pytest.mark.asyncio
async def test_a_stop_during_a_stream_with_no_lines_still_ends_the_turn_stopped() -> None:
    switch, out = StopSwitch(), []
    session = session_on(switch, out)
    provider = FakeProvider([Text("", delay_s=0.01)], sleep=stop_before_chunk(switch, 1))
    got = await run_turn(session, "Say nothing", io_for(FakeLink(observation()), out), settings(provider))
    assert (got.code, got.stderr) == (15, text.STOPPED)


@pytest.mark.asyncio
async def test_a_lost_client_keeps_the_lost_session_outcome() -> None:
    switch, out = StopSwitch(), []
    session = session_on(switch, out)
    provider = FakeProvider(TWENTY, sleep=stop_before_chunk(switch, 4, "peer_lost"))
    got = await run_turn(
        session, "Say twenty things", io_for(FakeLink(observation()), out), settings(provider)
    )
    assert (got.code, got.lost) == (6, True)


@pytest.mark.asyncio
async def test_two_agents_running_both_stop() -> None:
    """Test step 4: two agents, two apps, two streaming providers, one switch, one stop."""
    switch = StopSwitch()
    spans = Spans()
    textedit = AppRef(bundle_id="com.apple.TextEdit", pid=None, name="TextEdit")
    bo = AgentRef(id=AgentId("agt_bo"), name="Bo")
    outs: list[list[str]] = [[], []]
    sessions = [session_on(switch, outs[0]), session_on(switch, outs[1], agent=bo, target=textedit)]
    providers = [FakeProvider([Text('say "a"\n'), Stall()]), FakeProvider([Text('say "b"\n'), Stall()])]
    textedit_app = {"bundle_id": "com.apple.TextEdit", "pid": 77, "name": "TextEdit"}
    links = [FakeLink(observation()), FakeLink(observation("agt_bo", app=textedit_app))]
    runners = [
        asyncio.ensure_future(
            run_tracked(switch, s.agent.id, run_turn(s, "work", io_for(link, out), settings(p)))
        )
        for s, link, out, p in zip(sessions, links, outs, providers, strict=True)
    ]
    async with asyncio.timeout(2):
        while not all(p.pulls for p in providers):
            await asyncio.sleep(0)
    report = switch.stop("button")
    switch.record_spans(spans, 0.0)
    got = await asyncio.wait_for(asyncio.gather(*runners), 2)
    assert report.cancelled == 2 and [o.code for o in got] == [15, 15]
    assert all(p.closed for p in providers) and all(s.stopped for s in sessions)
    assert all(link.types() == ["observe"] for link in links)
    assert sorted((str(r["agent"]), r["app"]) for r in spans.rows) == [
        ("agt_bo", "com.apple.TextEdit"), ("agt_cli", "com.apple.Notes")
    ]  # fmt: skip
    await switch.drained()
