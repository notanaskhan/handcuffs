"""F066 streaming dispatch: the feature's test steps and the line semantics (docs/sprints/F066.md § 1, § 4.1,
§ 4.2; Rev 2 R3, R10). Offline: the Gated planner releases chunks on the rig's FakeClock."""

from dataclasses import replace
from typing import Any

import pytest

from hc.act.dispatcher import Dispatched
from hc.session import run_text as text
from unit.session.stream_support import Gated, Running, answer, live, settle, start, until

pytestmark = pytest.mark.asyncio
TAG = "[cli · Notes]"


def acted(r: Running) -> list[str]:
    """The target ref of every act written, in order."""
    return [a.body.target.ref for a in r.acts()]


async def test_line_1_act_is_written_before_line_2_arrives() -> None:  # TS1
    rig = live()
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    r.at(300)
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    assert r.now_ms() == 300  # written at 300 ms on the fake clock
    assert [seq for seq, _ in provider.yielded] == [0]  # line 2's chunk doesn't exist yet
    answer(r, 0)
    r.at(900)
    provider.chunk("tap e9\n")
    await until(lambda: len(r.acts()) == 2)
    assert r.now_ms() == 900
    answer(r, 1)
    provider.end()
    got = await r.outcome()
    assert got.code == text.EXIT_OK, r.err
    assert acted(r) == ["e8", "e9"]


async def test_rehearsal_line_1_event_prints_before_line_2_arrives() -> None:  # TS1, Rehearsal twin
    from unit.session.run_support import new_session

    session = new_session()
    provider = Gated(session._clock)  # type: ignore[arg-type]
    r = start(provider, session=session)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e1\n")
    await until(lambda: len(r.events("planned")) == 1)
    assert len(provider.yielded) == 1
    provider.chunk('say "hi"\n')
    provider.end()
    got = await r.outcome()
    assert got.code == 0 and [e["verb"] for e in r.events("planned")] == ["tap", "say"]
    assert "act" not in r.link.types()  # Rehearsal sends no act (dry-run default)


async def test_line_2_waits_for_line_1_result() -> None:  # TS2
    rig = live()
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e8\ntap e9\n")
    await until(lambda: len(r.acts()) == 1)
    observes = r.link.observes
    await settle(200)
    assert len(r.acts()) == 1 and r.link.observes == observes  # no step observe for line 2 either
    assert [x["action_id"] for x in r.events("acting")] == [r.acts()[0].body.action_id]
    answer(r, 0)
    await until(lambda: len(r.acts()) == 2)
    answer(r, 1)
    provider.end()
    assert (await r.outcome()).code == text.EXIT_OK
    assert acted(r) == ["e8", "e9"]


async def test_the_reader_keeps_reading_while_an_act_waits() -> None:  # L2, mutant 18
    rig = live()
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    for ref in ("e9", "e12", "e9", "e12"):
        provider.chunk(f"tap {ref}\n")
    await until(lambda: len(provider.yielded) == 5 and provider.waiting)  # every chunk read, act 1 pending
    assert len(r.acts()) == 1
    r.task.cancel()
    with pytest.raises(BaseException):  # noqa: B017 - CancelledError
        await r.task


class Card:
    """A stand-in for F183's card: the first action waits for the test, then counts as sent and fine."""

    def __init__(self) -> None:
        import asyncio

        self.go = asyncio.Event()
        self.asked = 0

    def wants(self, done: Dispatched, action: Any) -> bool:
        return self.asked == 0

    async def resolve(self, action: Any, done: Dispatched) -> Dispatched:
        self.asked += 1
        await self.go.wait()
        return replace(done, event="ready")


async def test_line_2_waits_for_the_card() -> None:  # TS2
    from unit.session.run_support import new_session

    session = new_session()
    provider = Gated(session._clock)  # type: ignore[arg-type]
    card = Card()
    r = start(provider, session=session, confirm=card)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e1\ntap e1\n")
    provider.end()
    await until(lambda: card.asked == 1)
    await settle(200)
    assert len(r.events("planned")) == 1  # line 2 waits while the card is up
    card.go.set()
    assert (await r.outcome()).code == 0
    assert len(r.events("planned")) == 2


async def test_stop_at_600_ms_never_dispatches_line_2() -> None:  # TS3, untracked (the before-line check)
    rig = live()
    session = rig.session
    provider = Gated(session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    r.at(300)
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    answer(r, 0)
    await until(lambda: len(r.events("result")) == 1)
    r.at(600)
    session.stop_switch.stop("gesture")
    observes = r.link.observes
    r.at(900)
    provider.chunk("tap e9\n")
    got = await r.outcome()
    assert got.code == 15
    assert acted(r) == ["e8"] and len(r.events("acting")) == 1 and r.link.observes == observes
    assert provider.closed


async def test_stop_at_600_ms_tracked_cancels_the_stream() -> None:  # TS3, tracked by the switch
    import asyncio

    from hc.session.stop import run_tracked

    rig = live()
    session = rig.session
    provider = Gated(session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    r.task.cancel()  # replaced below by the same turn under run_tracked
    with pytest.raises(asyncio.CancelledError):
        await r.task
    from hc.session.run_once import RunSettings, TurnIO, run_turn

    io = TurnIO(send=rig.link.send, inbox=rig.link.inbox, lost=rig.link.lost, clock=r.clock, timing=rig.spans,
                out=rig.printed.append, err=r.err.append)  # fmt: skip
    settings = RunSettings(loop=False, provider=provider, model="fake-model")
    task = asyncio.ensure_future(run_tracked(session.stop_switch, session.agent.id,
                                             run_turn(session, "x", io, settings)))  # fmt: skip
    await until(lambda: provider.requests != [])
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    answer(r, 0)
    await until(lambda: provider.waiting and len(r.events("result")) == 1)
    session.stop_switch.stop("gesture")
    got = await asyncio.wait_for(task, 5)
    assert got.code == 15 and provider.closed
    provider.chunk("tap e9\n")
    await settle(50)
    assert acted(r) == ["e8"]


async def test_stop_while_act_1_waits_ends_with_act_1_stopped() -> None:  # TS3 variant
    rig = live()
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e8\ntap e9\n")
    await until(lambda: len(r.acts()) == 1)
    rig.session.stop_switch.stop("gesture")
    got = await r.outcome()
    assert got.code == 15 and acted(r) == ["e8"]
    assert [e["status"] for e in r.events("result")] == ["deny.stopped"]  # act_send: "it may have acted"
    assert provider.closed


async def test_stop_while_waiting_prints_nothing_for_line_2() -> None:  # Rev 2 R3, mutant 22
    rig = live()
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    answer(r, 0)
    await until(lambda: provider.waiting and len(r.events("result")) == 1)
    await settle(20)  # the consumer now waits on the feed
    parse_spans = [s for s in rig.spans.rows if s["span"] == "parse"]
    rig.session.stop_switch.stop("gesture")
    provider.chunk("blorp \x1b nonsense\n")  # malformed: it would print a parse-error line
    got = await r.outcome()
    assert got.code == 15
    assert not any("parse error" in line for line in r.out)
    assert [s for s in rig.spans.rows if s["span"] == "parse"] == parse_spans


async def test_out_of_order_chunks_still_run_in_line_order() -> None:
    rig = live(held=False)
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e9\n", seq=1)
    provider.chunk("tap e12\n", seq=2)
    await settle(100)
    assert r.acts() == []  # nothing runs until chunk 0 arrives
    provider.chunk("tap e8\n", seq=0)
    provider.chunk("tap e8\n", seq=0)  # an identical resend never runs twice
    provider.end()
    assert (await r.outcome()).code == 0
    assert acted(r) == ["e8", "e9", "e12"]


async def test_a_line_split_across_chunks_runs_only_once_complete() -> None:
    rig = live(held=False)
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e1")
    await until(lambda: provider.waiting and len(provider.yielded) == 1)
    await settle(100)
    assert r.acts() == [] and r.events("denied") == []  # `tap e1` is not a line yet
    provider.chunk("2\n")
    provider.end()
    assert (await r.outcome()).code == 0
    assert acted(r) == ["e12"]


async def test_a_trailing_line_runs_only_after_a_clean_end() -> None:
    rig = live(held=False)
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e9\ntap e8")
    await until(lambda: len(r.acts()) == 1)
    await settle(100)
    assert acted(r) == ["e9"]
    provider.end()
    assert (await r.outcome()).code == 0
    assert acted(r) == ["e9", "e8"]


@pytest.mark.parametrize("ending", ["truncated", "fail"])
async def test_a_trailing_line_never_runs_after_a_failure(ending: str) -> None:  # mutant 6
    rig = live(held=False)
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e9\ntap e8")
    await until(lambda: len(r.events("result")) == 1)
    if ending == "truncated":
        provider.chunk("", truncated=True)
        provider.end()
    else:
        provider.fail()
    assert (await r.outcome()).code == text.EXIT_TURN
    assert acted(r) == ["e9"]


async def test_a_parse_error_mid_stream_prints_in_order_and_the_turn_goes_on() -> None:  # mutant 14
    rig = live(held=False)
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e8\n")
    await until(lambda: len(r.events("result")) == 1)
    provider.chunk("blorp \x1b[31m\n")
    provider.chunk("tap e9\n")
    provider.end()
    assert (await r.outcome()).code == 0
    assert acted(r) == ["e8", "e9"]
    (bad,) = [line for line in r.out if "parse error" in line]
    assert bad.startswith(f"{TAG} parse error, line 2:") and "\x1b" not in bad
    second = [i for i, line in enumerate(r.out) if line.startswith("acting:")][1]
    assert r.out.index(bad) < second


async def test_planner_ms_is_request_to_stream_end() -> None:  # Rev 2 R10
    rig = live()
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    r.at(300)
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    answer(r, 0)
    r.at(600)
    provider.chunk("tap e9\n")
    await until(lambda: len(r.acts()) == 2)
    r.at(900)
    provider.end()
    await until(lambda: provider.closed)
    await settle(20)
    r.at(2500)
    answer(r, 1)
    assert (await r.outcome()).code == 0
    (timing,) = [line for line in r.out if " timing: " in line]
    assert "planner 900.0 ms" in timing


async def test_parse_spans_one_per_content_line_with_ids_only() -> None:  # mutant 20
    rig = live(held=False)
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e8\n\n   \nblorp \x1b\n# a comment\ntap e9\n")
    provider.end()
    assert (await r.outcome()).code == 0
    spans = [s for s in rig.spans.rows if s["span"] == "parse"]
    assert [s["outcome"] for s in spans] == ["ok", "error", "ok", "ok"]
    acts = [a.body.action_id for a in r.acts()]
    assert [str(s.get("action")) if s.get("action") else None for s in spans] == [
        acts[0],
        None,
        None,
        acts[1],
    ]
    assert all(s["agent"] == "agt_cli" and s["turn"] is not None and s["app"] == "com.apple.Notes"
               for s in spans)  # fmt: skip
    assert all(set(s) <= {"agent", "span", "ms", "turn", "action", "app", "outcome"} for s in spans)


async def test_the_first_act_starts_before_the_inference_span_ends() -> None:  # L4 offline, spans
    rig = live()
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    r.at(300)
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    r.at(400)
    answer(r, 0)
    await until(lambda: len(r.events("result")) == 1)
    r.at(900)
    provider.end()
    assert (await r.outcome()).code == 0
    names = [s["span"] for s in rig.spans.rows]
    assert names.index("dispatch") < names.index("inference")
