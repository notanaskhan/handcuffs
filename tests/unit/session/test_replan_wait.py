"""web-act: a UI change while waiting re-plans from a fresh look; never "Not allowed", never an end.

Live case 2026-12-22 (Granola, Electron): "Clicking 'Search'" ✓, "Waiting for Granola" ✓, then "⊘ Not allowed:
look", and the task ended. The `look` after the `wait` was re-checked like an act step; the search panel had
moved the focus, so it was refused (`deny.focus_moved`) and `refused_step` ended the task.
"""

import json
from typing import Any

import pytest

from guardrails.action_path_drivers import YES, Case, rig
from hc.app.progress import BASE_KEYS
from hc.safety.focus_moved import FOCUS_MOVED, RECHECK_FAILED, STALE_TARGET
from hc.session import run_text as text
from hc.session.refusal import REPLAN_RULES
from hc.session.stale_lines import PLAN_STALE
from unit.session.test_refocus_live import Watch, moved, play

FP = "fp_" + "f" * 16


def denied(r: Any) -> list[dict[str, Any]]:
    printed: list[str] = r.session.printed
    return [
        rec for rec in (json.loads(x) for x in printed if x.startswith("{")) if rec.get("event") == "denied"
    ]


@pytest.mark.asyncio
async def test_a_look_after_a_wait_is_never_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("wait", (), 0))
    watch = Watch(change=moved)
    watch.install(monkeypatch, r)
    run = await play(r, "wait 1", "look")
    assert denied(r) == [] and "observe" not in watch.order  # no re-check for a look
    assert not any(text.FOCUS_MOVED in line for line in run.err)


@pytest.mark.asyncio
async def test_a_tap_after_a_wait_with_focus_moved_re_plans(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("wait", (), 0))
    watch = Watch(change=moved)
    watch.install(monkeypatch, r)
    run = await play(r, "wait 1", "tap e8")
    rules = [rec["rule_ids"][0] for rec in denied(r)]
    assert rules and rules[0] == FOCUS_MOVED
    assert run.err[0].endswith(text.replanning(1, 1))  # looking again, not an end
    assert all(rec.get("replan") is True for rec in denied(r))
    assert all(frozenset(rec) != BASE_KEYS for rec in denied(r))  # the bar's step list skips them


@pytest.mark.asyncio
async def test_a_card_re_check_that_cant_be_trusted_re_plans(monkeypatch: pytest.MonkeyPatch) -> None:
    r = rig(monkeypatch, Case("yes", ("tap e5",), 0, answers=(YES,)))
    Watch(change=lambda b: None).install(monkeypatch, r)
    run = await play(r, "tap e5")
    assert denied(r)[0]["rule_ids"] == [RECHECK_FAILED]
    assert run.err[0].endswith(text.replanning(1, 1))
    assert not any(text.RECHECK_FAILED in line for line in run.err)


def test_every_re_plan_rule_is_marked() -> None:
    assert frozenset({PLAN_STALE, STALE_TARGET, FOCUS_MOVED, RECHECK_FAILED}) == REPLAN_RULES


# --- live case 23:10 (Chrome): cmd+t, wait, look after a structural change -------------------------------


def _new_tab(index: int, body: Any) -> Any:
    """From the step observe after the first act on, the window has one more row (a new tab's address bar),
    and it has the focus (cmd+t focuses it): a look after a wait used to be refused on that moved focus."""
    if index < 2:
        return body
    rows = [e.model_copy(update={"flags": [f for f in e.flags if f != "focused"]}) for e in body.elements]
    extra = body.elements[-1].model_copy(update={"ref": "e40", "fingerprint": FP, "label": "New page",
                                                 "flags": ["enabled", "focused", "editable"]})  # fmt: skip
    return body.model_copy(update={"elements": [*rows, extra]})


@pytest.mark.asyncio
async def test_keys_wait_look_after_a_structural_change_re_observes_and_finishes() -> None:
    from unit.session.step_support import Turns, live_rig
    from unit.session.step_support import play as play_live

    run = live_rig(change=_new_tab)
    planner = Turns(["keys cmd+t", "wait 100", "look", "tap e8"], ["tap e9", 'done "Opened a new tab"'])
    got = await play_live(run, planner, loop=True, limit_s=30)
    assert got.code == text.EXIT_OK, got.err
    records = run.records()
    assert [r for r in records if r.get("event") == "denied"] == []  # the look is never "Not allowed"
    assert len(planner.requests) == 2  # the look ended turn 1; turn 2 planned from a fresh observation
    assert [a.body.target.ref for a in run.link.act_messages() if a.body.target is not None] == ["e9"]
    assert "Steps you already ran in this task" in planner.requests[1].prompt


@pytest.mark.asyncio
async def test_a_stale_plan_refusal_of_an_input_line_re_plans_and_never_pauses() -> None:
    """A structural change after the first act makes the next tap stale (`deny.plan_stale`): the rest of the
    turn is dropped, the run looks again and re-plans, marked so the bar never shows "Not allowed"."""
    from unit.session.step_support import Turns, live_rig
    from unit.session.step_support import play as play_live

    run = live_rig(change=_new_tab)
    planner = Turns(["keys cmd+t", "tap e8"], ["keys cmd+t", "tap e8"], ["keys cmd+t", "tap e8"],
                    ["tap e9", 'done "ok"'])  # fmt: skip
    got = await play_live(run, planner, loop=True, limit_s=30)
    stale = [r for r in run.records() if r.get("event") == "denied"]
    assert stale and all(r["rule_ids"] == [PLAN_STALE] and r.get("replan") is True for r in stale)
    assert not any("paused" in line for line in got.err + got.out)
    assert len(planner.requests) >= 2


# --- live case 23:29 (Chrome): the launch moved the front app; the next keys was refused focus_changed ------


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["focus_changed", "wrong_app", "unreachable", "stale"])
async def test_a_transient_client_refusal_re_observes_and_retries(reason: str) -> None:
    from unit.session.step_support import Turns, live_rig
    from unit.session.step_support import play as play_live

    run = live_rig(results=[("verified", None), ("refused", reason), ("verified", None)])
    planner = Turns(['launch "Notes"'], ["keys cmd+l"], ["keys cmd+l", 'done "Focused the address bar"'])
    got = await play_live(run, planner, loop=True, limit_s=30)
    assert got.code == text.EXIT_OK, got.err
    assert any(text.replanning(1, 1) in line for line in got.err)  # looked again, never an end
    assert len(run.link.act_messages()) == 3
    observes = run.link.observe_messages()
    assert sum(1 for m in observes if m.body.step is False) == 3  # each turn from a fresh turn observation
