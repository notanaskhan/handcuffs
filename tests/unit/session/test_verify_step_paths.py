"""F061 live-path tests, part 2 (docs/sprints/F061.md Rev 2 § 11.6, 11.7, 11.10, 11.11; T16, T31-T33, T35,
T36): the summary on every return path, the lost client and the bound on the after-observe, the "before" row,
and the direct settle cases (binding, acts only)."""

import asyncio
import json
from typing import Any

import pytest

from hc.act.dispatcher import Dispatched
from hc.providers.fake import Text
from hc.session import run_text as text
from hc.wire.observe import ObservationBody
from unit.session.step_support import LiveRun, Turns, play
from unit.session.verify_support import (
    STALE,
    TAG,
    Decisions,
    kind,
    picked,
    rig,
    summaries,
)

pytestmark = pytest.mark.asyncio

# --- T31, T32: the summary on every return path ------------------------------------------------------------


async def test_a_cancel_during_the_after_observe_still_prints_the_summary_once() -> None:
    run = rig([("unverifiable", None)], change=lambda i, b: None if i == 2 else b)
    task = asyncio.create_task(play(run, ["tap e8"], grace=5.0))
    for _ in range(500):
        if run.link.observes >= 3:
            break
        await asyncio.sleep(0)
    assert run.link.observes == 3
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert summaries(run) == [f"{TAG} steps: 1 couldn't check"]
    assert kind(run) == [("unverifiable", None, "maybe", "unverified")]


async def test_an_internal_error_prints_one_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    from hc.session import run_once

    real = run_once.build_planner_prompt
    calls: list[int] = []

    def broken(**kw: Any) -> Any:
        calls.append(1)
        if len(calls) > 1:
            raise RuntimeError("internal")
        return real(**kw)

    monkeypatch.setattr(run_once, "build_planner_prompt", broken)
    run = rig([("verified", None), STALE])
    done = await play(run, Turns(["tap e8", "tap e9"], ["tap e12"]))
    assert done.code == text.EXIT_TURN and text.INTERNAL in done.err
    assert summaries(run) == [f"{TAG} steps: 1 checked; 1 refused"]


# --- T33: a lost client, and the bound on the after-observe ------------------------------------------------


async def test_a_lost_client_gets_no_after_observe() -> None:
    run = rig([("unverifiable", None)])
    run.link.after_act[0] = run.link.lost.set
    await play(run, ["tap e8"])
    # F067: unverifiable re-plans, so a third observe is turn 2's own look (step False), no after-observe
    assert [m.body.step for m in run.link.observe_messages()] == [False, True, False]
    assert kind(run) == [("unverifiable", None, "maybe", "unverified")]


@pytest.mark.timing
async def test_the_after_observe_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    from hc.decide.check import ABANDON_S, DEFAULT_TIMEOUT_S
    from hc.session import verify_step

    assert verify_step.AFTER_OBSERVE_LIMIT_S == 2.25
    assert verify_step.WORST_CASE_S == pytest.approx(2.25 + DEFAULT_TIMEOUT_S + ABANDON_S) == 2.70
    monkeypatch.setattr(verify_step, "AFTER_OBSERVE_LIMIT_S", 0.05)
    run = rig([("unverifiable", None)], change=lambda i, b: None if i == 2 else b)
    loop = asyncio.get_running_loop()
    start = loop.time()
    await play(run, ["tap e8"], grace=5.0)
    assert loop.time() - start < 2.0  # the 5 s reply grace was cut by the bound
    assert kind(run) == [("unverifiable", None, "maybe", "unverified")]


# --- T36: which row "before" comes from -------------------------------------------------------------------


async def test_before_is_the_step_check_row_and_after_the_fresh_one() -> None:
    decider = Decisions(Text("unsure"))
    run = rig([("unverifiable", None)], decider=decider, change=picked({0: True, 1: False, 2: True}))
    await play(run, ["tap e8"])
    [asked] = decider.step_requests()
    assert "before: value=none; selected=no;" in asked.prompt
    assert "after: value=none; selected=yes;" in asked.prompt


async def test_a_missing_target_after_the_act_is_unknown() -> None:
    decider = Decisions(Text("unsure"))

    def gone(i: int, b: ObservationBody) -> ObservationBody:
        return b.model_copy(update={"elements": [e for e in b.elements if e.ref != "e8"]}) if i == 2 else b

    run = rig([("unverifiable", None)], decider=decider, change=gone)
    await play(run, ["tap e8"])
    [asked] = decider.step_requests()
    assert "after: value=none; selected=unknown;" in asked.prompt


# --- direct settle cases: binding (T16) and acts only (T35) -------------------------------------------------


async def test_unbound_and_non_act_results() -> None:
    from hc.session import verify_step

    run = rig([("verified", None)])
    await play(run, ["tap e8"])
    [act] = run.link.act_messages()
    io = verify_step_io(run)
    other = run.link.act_messages()[0].model_copy(
        update={"body": act.body.model_copy(update={"action_id": "act_" + "f" * 24})}
    )
    action = probe_action()
    run.session.outcomes.begin_run()
    await verify_step.settle(run.session, io, action, Dispatched(None, "ready", sent=True, status="verified",
                                                                 act=other, act_us=5))  # fmt: skip
    await verify_step.settle(run.session, io, probe_action(), Dispatched(None, "ready", sent=True,
                                                                         status="verified"))  # fmt: skip
    await verify_step.settle(run.session, io, probe_action(), Dispatched(None, "ready", sent=True, act=act,
                                                                         bring=object(), status="verified"))  # type: ignore[arg-type]  # fmt: skip
    records = [json.loads(line) for line in io_lines if line.startswith("{")]
    found = [(r["kind"], r["cause"]) for r in records if r["event"] == "outcome"]
    assert found == [("unverifiable", "unbound")]


io_lines: list[str] = []


def verify_step_io(run: LiveRun) -> Any:
    from hc.core.clock import FakeClock
    from hc.session.run_once import TurnIO

    io_lines.clear()
    return TurnIO(send=run.link.send, inbox=run.link.inbox, lost=run.link.lost, clock=FakeClock(),
                  timing=run.spans, out=io_lines.append, err=io_lines.append)  # fmt: skip


def probe_action() -> Any:
    from hc.core.action import Verb
    from unit.session.run_support import action

    return action(Verb.TAP, "e8")
