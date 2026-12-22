"""web-act: loop / no-progress detection and the planner's own step trail, in any app.

Live case 2026-12-22 (Chrome): the task bar showed 37+ steps of "press keys", "wait", "look" and never ended;
each turn's note was integers only, so the planner re-ran "open a new tab" from the TRANSCRIPT every turn.
Unit tests of `Trail`, then the loop on the armed Live rig (real Session, Gate, Dispatcher; fake client and
planner). Offline.
"""

import json
from typing import Any

import pytest

from hc.act.dispatcher import Dispatched
from hc.core.action import Verb
from hc.safety.intent import TargetInfo
from hc.session import run_text as text
from hc.session.progress_watch import (
    NO_ACTIONS_NOTE,
    NO_ACTIONS_SAID,
    NO_PROGRESS_SAID,
    NO_PROGRESS_TURNS,
    Stop,
    Trail,
)
from unit.session.run_support import action
from unit.session.step_support import Turns, live_rig, play

CANARY = "Zq9CANARY"


class Resolver:
    def __init__(self, info: TargetInfo | None) -> None:
        self.info = info

    def resolve(self, ref: str) -> TargetInfo | None:
        return self.info


def ok(status: str | None = "verified") -> Dispatched:
    return Dispatched(None, "acting", sent=True, status=status)


def turn_of(trail: Trail, *steps: tuple[Any, Dispatched]) -> Stop | None:
    for act, done in steps:
        trail.add(act, done, Resolver(None))
    return trail.end_turn(ran=len(steps), noise=0)


def test_wait_and_look_cycles_stop_after_n_turns() -> None:
    trail = Trail()
    wait_look = ((action(Verb.WAIT, ms=500), Dispatched(None, "planned")),
                 (action(Verb.LOOK), Dispatched(None, "planned")))  # fmt: skip
    got = [turn_of(trail, *wait_look) for _ in range(NO_PROGRESS_TURNS)]
    assert got == [None] * (NO_PROGRESS_TURNS - 1) + [Stop.NO_PROGRESS]


def test_new_verified_work_resets_the_count() -> None:
    trail = Trail()
    assert turn_of(trail, (action(Verb.LOOK), Dispatched(None, "planned"))) is None
    assert turn_of(trail, (action(Verb.WAIT, ms=1), Dispatched(None, "planned"))) is None
    assert turn_of(trail, (action(Verb.TAP, "e1"), ok())) is None
    assert trail.quiet == 0
    assert turn_of(trail, (action(Verb.PUT, "e2", text="x", where="replace"), ok())) is None
    assert trail.quiet == 0


def test_the_same_verified_pattern_three_times_in_a_row_is_a_loop() -> None:
    trail = Trail()
    same = ((action(Verb.TAP, "e1"), ok()),)
    results = [turn_of(trail, *same) for _ in range(NO_PROGRESS_TURNS + 1)]
    assert results[0] is None and results[-1] is Stop.NO_PROGRESS


def test_an_empty_reply_retries_once_then_stops() -> None:
    trail = Trail()
    assert trail.end_turn(ran=0, noise=2) is Stop.RETRY_NO_ACTIONS
    assert trail.end_turn(ran=0, noise=1) is Stop.NO_ACTIONS
    trail = Trail()
    assert trail.end_turn(ran=0, noise=1) is Stop.RETRY_NO_ACTIONS
    assert turn_of(trail, (action(Verb.TAP, "e1"), ok())) is None
    assert trail.end_turn(ran=0, noise=1) is Stop.RETRY_NO_ACTIONS  # not two in a row


def test_the_trail_note_is_closed_vocabulary_only() -> None:
    trail = Trail()
    hostile = TargetInfo(role="AXTextField", label=CANARY, value=CANARY, near=CANARY, in_web=True)
    trail.add(action(Verb.KEYS, combo="cmd+t"), ok(), Resolver(None))
    trail.add(action(Verb.PUT, "e7", text=CANARY, where="replace"), ok(), Resolver(hostile))
    trail.add(action(Verb.KEYS, combo=f"cmd+{CANARY}"), ok(), Resolver(None))  # not a key name: just "keys"
    trail.add(action(Verb.TAP, "e9"), Dispatched(None, "denied"), Resolver(TargetInfo(role=CANARY)))
    trail.add(action(Verb.WAIT, ms=500), Dispatched(None, "planned"), Resolver(None))  # not shown
    note = trail.note()
    assert note is not None and CANARY not in note and "e7" not in note and "e9" not in note
    assert "1. keys cmd+t (done)" in note
    assert "2. put into a field on the page (done)" in note
    assert "3. keys (done)" in note
    assert "4. tap on an element (not done)" in note
    assert "wait" not in note


@pytest.mark.asyncio
async def test_a_live_keys_wait_look_loop_stops_with_a_plain_sentence() -> None:
    run = live_rig()
    planner = Turns(["keys cmd+t", "wait 100", "look"])
    got = await play(run, planner, loop=True, limit_s=30)
    assert got.code == text.EXIT_TURN
    assert len(planner.requests) <= NO_PROGRESS_TURNS + 1  # the first turn was new work; not the 30-step cap
    assert any(NO_PROGRESS_SAID in x for x in got.out + got.err)
    [end] = [r for r in run.records() if r.get("event") == "task_end"]
    assert end["end"] == "could_not"
    # every later turn was told what already ran (closed vocabulary), so it can't redo "open a new tab"
    second = planner.requests[1].prompt
    assert "Steps you already ran in this task" in second and "keys cmd+t" in second


@pytest.mark.asyncio
async def test_a_prose_only_reply_gets_one_retry_note_then_stops() -> None:
    run = live_rig()
    planner = Turns(["I will now open a new tab for you."])
    got = await play(run, planner, loop=True, limit_s=30)
    assert got.code == text.EXIT_TURN and len(planner.requests) == 2
    assert NO_ACTIONS_NOTE in planner.requests[1].prompt
    assert any(NO_ACTIONS_SAID in x for x in got.out + got.err)


@pytest.mark.asyncio
async def test_a_prose_reply_then_actions_goes_on() -> None:
    run = live_rig()
    planner = Turns(["Sure, here is my plan."], ["tap e8", 'done "ok"'])
    got = await play(run, planner, loop=True, limit_s=30)
    assert got.code == text.EXIT_OK, got.err
    assert len(planner.requests) == 2
    assert json.dumps([r for r in run.records() if r.get("event") == "task_end"]).count('"done"') == 1
