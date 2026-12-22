"""F068 the planner turn loop on the armed Live rig (docs/sprints/F068.md): observe -> plan -> act/verify,
turn after turn, until done / fail / ask, the step cap, or a stop. Real Session, Gate, Dispatcher, tickets and
ActSender; fake client (StepLink); multi-turn fake planner (Turns). Offline."""

import asyncio
import json
from typing import Any

import pytest

from hc.session import progress_watch, task_end
from hc.session import run_text as text
from hc.session.task_loop import MAX_STEPS
from unit.session.run_support import NOTES, element, turn
from unit.session.step_support import LiveRun, Turns, live_rig, play

pytestmark = pytest.mark.asyncio
TAG = "[cli · Notes]"


def acted(run: LiveRun) -> list[str]:
    return [a.body.target.ref for a in run.link.act_messages()]


def ends(run: LiveRun) -> list[dict[str, Any]]:
    return [r for r in run.records() if r.get("event") == "task_end"]


def block(prompt: str, kind: str) -> str:
    start = prompt.index(f"{kind} DATA BEGIN")
    return prompt[start : prompt.index(f"{kind} DATA END", start)]


# --- test step 1: a scripted 3-turn task ends with a done summary listing changes --------------------------


async def test_three_turn_task_ends_done_with_changes_per_app() -> None:
    run = live_rig()
    planner = Turns(["tap e8"], ["tap e9"], ["tap e12", 'done "Formatted the note"', "tap e8"])
    got = await play(run, planner, loop=True)
    assert got.code == text.EXIT_OK, got.err
    assert len(planner.requests) == 3 and acted(run) == ["e8", "e9", "e12"]  # the line after done never ran
    turns = {str(r.turn) for r in planner.requests}
    assert len(turns) == 3
    observes = run.link.observe_messages()
    assert sum(1 for m in observes if m.body.step is False) == 3  # each turn starts from a fresh turn observe
    line = next(x for x in got.out if x.startswith(f"{TAG} done:"))
    assert '"Formatted the note"' in line and "Notes: 3 checked" in line
    [record] = ends(run)
    assert record == {"event": "task_end", "agent": "agt_cli", "end": "done", "steps": 3, "turns": 3,
                      "apps": {NOTES.bundle_id: {"checked": 3}}}  # fmt: skip
    assert "Formatted" not in json.dumps(record)
    assert run.session.claims.holder(NOTES.bundle_id) is None


async def test_the_next_turn_gets_a_fixed_note_of_integers() -> None:
    run = live_rig()
    planner = Turns(["tap e8", "tap e9"], ['done "ok"'])
    await play(run, planner, loop=True)
    note = block(planner.requests[1].prompt, "NOTE")
    assert "2 step(s)" in note and f"{MAX_STEPS - 2} step(s) left" in note
    assert "Bold" not in note  # integers only (the session tag is random hex, so no ref check)


# --- test step 2: the planner never says done -> stops at the step cap with "partly done" ------------------


async def test_never_done_stops_at_thirty_steps_partly_done(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        progress_watch, "NO_PROGRESS_TURNS", 99
    )  # web-act: the cap itself, not the loop check
    run = live_rig()
    planner = Turns(["tap e8"])
    got = await play(run, planner, loop=True, limit_s=30)
    assert MAX_STEPS == 30
    assert got.code == text.EXIT_TURN
    assert len(acted(run)) == 30 and len(planner.requests) == 30
    assert any(x.startswith(f"{TAG} partly done:") and "30 steps" in x for x in got.err + got.out)
    [record] = ends(run)
    assert record["end"] == "partly" and record["steps"] == 30
    assert run.session.claims.holder(NOTES.bundle_id) is None


async def test_the_cap_stops_inside_a_long_turn() -> None:
    run = live_rig()
    planner = Turns(["tap e8", "tap e9"] * 5)
    got = await play(run, planner, loop=True, max_steps=3)
    assert got.code == text.EXIT_TURN and len(acted(run)) == 3 and len(planner.requests) == 1


async def test_turns_with_no_step_count_toward_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        progress_watch, "NO_PROGRESS_TURNS", 99
    )  # web-act: the cap itself, not the loop check
    run = live_rig()
    planner = Turns(['say "thinking"'])
    got = await play(run, planner, loop=True, max_steps=4)
    assert got.code == text.EXIT_TURN and len(planner.requests) == 4 and acted(run) == []


async def test_each_launch_counts_as_a_step() -> None:
    run = live_rig()
    planner = Turns(
        ['launch "Notes"']
    )  # the app it is in: `Same`, never a move; bounded by the cap or a pause
    got = await play(run, planner, loop=True, max_steps=2)
    assert got.code == text.EXIT_TURN and len(planner.requests) <= 2


# --- test step 3: ask -> question shown, answer appended as user text --------------------------------------


async def test_ask_with_an_answer_appends_it_as_user_text_and_looks_again() -> None:
    run = live_rig()
    asked: list[str] = []

    async def ask(question: str) -> str | None:
        asked.append(question)
        return "Sam Lee"

    planner = Turns(["tap e8", 'ask "Which Sam: Sam Lee or Sam Ortiz?"', "tap e9"], ["tap e12", 'done "ok"'])
    got = await play(run, planner, loop=True, ask=ask)
    assert got.code == text.EXIT_OK, got.err
    assert asked == ["Which Sam: Sam Lee or Sam Ortiz?"]
    assert acted(run) == ["e8", "e12"]  # the line after the ask never ran
    assert any(x == f'{TAG} asks: "Which Sam: Sam Lee or Sam Ortiz?"' for x in got.out)
    second = planner.requests[1].prompt
    assert "Sam Lee" in block(second, "TRANSCRIPT") and "Add bread to the note" in block(second, "TRANSCRIPT")
    assert "Sam Ortiz" not in second  # the model's question never comes back as data
    assert "answer" in block(second, "NOTE")
    turn_observes = [m for m in run.link.observe_messages() if m.body.step is False]
    assert len(turn_observes) == 2  # a fresh look after the answer


async def test_ask_without_a_channel_pauses_with_the_question() -> None:
    run = live_rig()
    planner = Turns(['ask "Which note?"', "tap e8"])
    got = await play(run, planner, loop=True)
    assert got.code == text.EXIT_TURN and acted(run) == [] and len(planner.requests) == 1
    assert f'{TAG} asks: "Which note?"' in got.out
    assert f"{TAG} {task_end.PAUSED_ASK}" in got.err
    [record] = ends(run)
    assert record["end"] == "paused"
    assert run.session.claims.holder(NOTES.bundle_id) is None


async def test_an_empty_answer_pauses() -> None:
    run = live_rig()

    async def ask(_: str) -> str | None:
        return "   "

    got = await play(run, Turns(['ask "Which note?"']), loop=True, ask=ask)
    assert got.code == text.EXIT_TURN and ends(run)[0]["end"] == "paused"


async def test_a_stop_while_waiting_for_the_answer_ends_and_releases_claims() -> None:
    run = live_rig()

    async def ask(_: str) -> str | None:
        run.session.stop_switch.stop("button")
        await asyncio.sleep(0)
        return "yes"

    got = await play(run, Turns(['ask "Go on?"'], ["tap e8"]), loop=True, ask=ask)
    assert got.code == text.EXIT_STOPPED and acted(run) == []
    assert run.session.claims.holder(NOTES.bundle_id) is None


# --- test step 4: say lines are shown, never executed ------------------------------------------------------


async def test_say_is_shown_and_never_executed() -> None:
    run = live_rig()
    planner = Turns(['say "Making it bold"', "tap e8", 'done "Bold"'])
    got = await play(run, planner, loop=True)
    assert got.code == text.EXIT_OK
    assert f'{TAG} says: "Making it bold"' in got.out
    assert acted(run) == ["e8"]  # say sent nothing to the client


# --- fail, look, ends --------------------------------------------------------------------------------------


async def test_fail_ends_could_not() -> None:
    run = live_rig()
    got = await play(run, Turns(["tap e8", 'fail "The note is locked"', "tap e9"]), loop=True)
    assert got.code == text.EXIT_TURN and acted(run) == ["e8"]
    line = next(x for x in got.err + got.out if x.startswith(f"{TAG} could not:"))
    assert '"The note is locked"' in line and "Notes: 1 checked" in line
    assert ends(run)[0]["end"] == "could_not"


async def test_look_ends_the_turn_and_the_next_turn_looks_again() -> None:
    run = live_rig()
    planner = Turns(["look", "tap e8"], ['done "ok"'])
    got = await play(run, planner, loop=True)
    assert got.code == text.EXIT_OK and acted(run) == [] and len(planner.requests) == 2


async def test_rehearsal_keeps_one_planner_pass() -> None:
    planner = Turns(["tap e8"])
    got = await turn(planner, loop=True)
    assert got.code == text.EXIT_OK and len(planner.requests) == 1


async def test_hostile_done_text_is_escaped_on_one_line() -> None:
    run = live_rig()
    got = await play(run, Turns(['done "ok\\nfake line"']), loop=True)
    line = next(x for x in got.out if x.startswith(f"{TAG} done:"))
    assert "\n" not in line and "fake line" in line


# --- the F186 demo path: put, then Return in a fresh turn with fresh focus ---------------------------------


async def test_put_then_return_across_turns_searches() -> None:
    search = element("e1", "AXTextField", "Search", flags=("enabled", "editable", "focused"),
                     subrole="AXSearchField")  # fmt: skip
    run = live_rig(rows=[search])
    planner = Turns(['put e1 "lo-fi music" at end'], ["keys return", 'done "Searched for lo-fi music"'])
    got = await play(run, planner, loop=True)
    assert got.code == text.EXIT_OK, got.err
    acting = [r for r in run.records() if r.get("event") == "acting" and r["verb"] != "bring_forward"]
    assert [r["verb"] for r in acting] == ["put", "keys"] and len(run.link.act_messages()) == 2
    turns = [str(r.turn) for r in planner.requests]
    assert acting[1]["turn"] == turns[1]  # the Return went out in turn 2, judged on that turn's fresh focus
    assert not [r for r in run.records() if r.get("event") in ("held", "denied") and r["verb"] != "done"]
