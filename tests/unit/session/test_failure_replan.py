"""F067 failure handling on the armed Live rig (docs/sprints/F067.md § 1, § 3 T1-T11, Rev 2 R2, R3, R7): a
failed,
refused or unverifiable step drops the rest of the turn, re-observes and re-plans with one fixed note; at most
2 retries per step, then the run pauses; a provider refusal, a stop or a replacement always ends the run.

step_support rig: real Session, Gate, Dispatcher, tickets and ActSender; fake client; multi-turn fake planner.
"""

from typing import Any

import pytest

from hc.providers import anthropic_events
from hc.providers.fake import Fail, Stall, Text
from hc.session import progress_watch
from hc.session import run_text as text
from hc.session.act_send import NO_ANSWER
from hc.session.outcome import Cause, Effect, Kind, StepOutcome, failure_note
from hc.session.task_loop import MAX_STEPS
from unit.session.run_support import CANARY, element
from unit.session.step_support import NO_REPLY, ROWS, LiveRun, Turns, live_rig, play
from unit.session.stream_support import Gated, answer, settle, start, until
from unit.session.verify_support import Decisions, rig

pytestmark = pytest.mark.asyncio
TAG = "[cli · Notes]"
FAILED = ("failed", "no_effect")
OK = ("verified", None)


def acted(run: LiveRun) -> list[str]:
    return [a.body.target.ref for a in run.link.act_messages()]


def decided(run: LiveRun, turn: str) -> list[int]:
    """The line numbers of `turn` that reached the gate (acting, would-do or denied records)."""
    return [r["line_no"] for r in run.records() if r.get("turn") == turn and "line_no" in r]


def parsed(run: LiveRun, turn: str) -> int:
    return sum(1 for s in run.spans.rows if s.get("span") == "parse" and s.get("turn") == turn)


def paused(run: LiveRun) -> list[dict[str, Any]]:
    return [r for r in run.records() if r.get("event") == "paused"]


# --- T1: line 2 of 4 fails (feature step 1) -----------------------------------------------------------------


async def test_line_2_of_4_fails_lines_3_and_4_never_run() -> None:
    run = live_rig(results=[OK, FAILED])
    planner = Turns(["tap e8", "tap e9", "tap e12", "tap e8"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK, done.err
    assert acted(run) == ["e8", "e9", "e12"]
    assert run.link.types() == ["observe", "observe", "act", "observe", "act", "observe", "observe", "act"]
    first, second = (str(r.turn) for r in planner.requests)
    assert first != second
    assert decided(run, first) == [1, 2] and parsed(run, first) == 2  # lines 3-4: never parsed nor gated
    assert run.link.observe_messages()[3].body.step is False  # turn 2 starts from a fresh turn observation
    assert f"{TAG} {text.retrying('failed', 2, 1)}" in done.err


async def test_lines_still_streaming_after_the_failure_never_run() -> None:  # T1b
    rig_ = live_rig(act_timeout_s=5.0, results=[NO_REPLY] * 8)
    r = start(Gated(rig_.session._clock), rig=rig_)  # type: ignore[arg-type]
    provider = r.provider
    await until(lambda: provider.requests != [])
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    answer(r, 0, "failed", "no_effect")
    await until(lambda: len(provider.requests) == 2)  # the re-plan asked again; the old stream was closed
    provider.chunk("tap e9\n")  # turn 2's line 1
    await until(lambda: len(r.acts()) == 2)
    answer(r, 1)
    provider.end()
    got = await r.outcome()
    assert got.code == text.EXIT_OK and [a.body.target.ref for a in r.acts()] == ["e8", "e9"]
    assert len([s for s in r.spans.rows if s["span"] == "cost"]) == 2


# --- T2: three failures on the same step (feature step 2) ---------------------------------------------------


async def test_three_failures_on_the_same_step_pause_the_task() -> None:
    run = live_rig(results=[FAILED, FAILED, FAILED, OK])
    planner = Turns(["tap e8"])
    done = await play(run, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 3 and len(acted(run)) == 3
    assert f"{TAG} {text.retrying('failed', 1, 1)}" in done.err
    assert f"{TAG} {text.retrying('failed', 1, 2)}" in done.err
    assert done.err[-1] == f"{TAG} {text.paused(1, 3)}"
    assert paused(run) == [{"agent": "agt_cli", "event": "paused", "step": 1, "tries": 3, "why": "failed"}]


async def test_progress_resets_the_count() -> None:  # T2b
    run = live_rig(results=[OK, FAILED, FAILED, OK, FAILED, FAILED, OK, OK])
    planner = Turns(["tap e8", "tap e9"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK, done.err
    assert len(planner.requests) == 5 and paused(run) == []


async def test_a_stop_with_the_third_failure_wins_over_the_pause() -> None:  # T8b
    run = live_rig(results=[FAILED, FAILED, FAILED])
    run.link.after_act[2] = lambda: run.session.stop_switch.stop("gesture")
    planner = Turns(["tap e8"])
    done = await play(run, planner)
    assert done.code == text.EXIT_STOPPED and paused(run) == [] and len(planner.requests) == 3


# --- T3: the note (feature step 3) --------------------------------------------------------------------------


async def test_the_planner_gets_one_fixed_failure_note_and_no_screen_text() -> None:
    rows = [*ROWS, element("e20", "AXStaticText", CANARY, value=CANARY)]
    run = live_rig(rows=rows, results=[OK, FAILED])
    run.link.readback = CANARY
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK
    first, second = (r.prompt for r in planner.requests)
    want = failure_note(2, StepOutcome(Kind.FAILED, Cause.NO_EFFECT, Effect.MAYBE), done=1, consecutive=1)
    assert want in second and want not in first
    assert first.count(CANARY) == second.count(CANARY) > 0  # only the SCREEN fence carries it
    assert CANARY not in "\n".join(done.out + done.err)


# --- T4: the table, end to end ------------------------------------------------------------------------------


@pytest.mark.parametrize("result", [
    ("failed", "no_effect"), ("failed", "stale"), ("failed", "mismatch"), ("failed", "unsupported"),
    ("failed", "ax_error"), ("failed", "timeout"), ("unverifiable", None), ("refused", "expired"),
    ("refused", "busy"),
])  # fmt: skip
async def test_these_re_plan(result: tuple[str, str | None]) -> None:
    run = live_rig(results=[result])
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK, done.err
    assert len(planner.requests) == 2 and acted(run) == ["e8", "e12"]


@pytest.mark.parametrize("result", [
    ("refused", "secure_field"),  # web-act: focus_changed / wrong_app re-plan once (test_replan_wait.py)
    ("refused", "not_armed"), ("refused", "bad_ticket"), ("refused", "replayed"), ("refused", "private_mode"),
    NO_REPLY,
])  # fmt: skip
async def test_these_end_the_run(result: tuple[str, str | None]) -> None:
    run = live_rig(results=[result], act_timeout_s=0.05)
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 1 and acted(run) == ["e8"]
    if result == NO_REPLY:
        assert any(NO_ANSWER in line or "no answer" in line for line in run.printed)


async def test_a_verified_answer_without_act_us_ends_the_run() -> None:  # Rev 2 R3: inconsistent
    run = live_rig(results=[OK])
    run.link.act_us[0] = None
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 1 and acted(run) == ["e8"]


async def test_a_gate_denial_still_lets_the_turn_go_on() -> None:  # Rev 2 approval note 2
    run = live_rig()
    planner = Turns(["tap e99", "tap e8"])  # an unknown ref is refused before the gate; not a step
    done = await play(run, planner)
    assert done.code == text.EXIT_OK and acted(run) == ["e8"] and len(planner.requests) == 1


# --- T5: unverifiable re-plans whatever the step_done check says --------------------------------------------


@pytest.mark.parametrize("says", ["done", "unsure", "not_done"])
async def test_unverifiable_re_plans_and_is_never_resent(says: str) -> None:
    run = rig([("unverifiable", None)], decider=Decisions(Text(says)))
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK and len(planner.requests) == 2
    ids = [a.body.action_id for a in run.link.act_messages()]
    assert acted(run) == ["e8", "e12"] and len(set(ids)) == 2


# --- T7: a provider refusal is terminal for the task (F066 security L2) -------------------------------------


async def test_a_refusal_in_the_re_planned_turn_ends_the_run() -> None:
    run = live_rig(results=[FAILED])
    planner = Turns(["tap e8"])
    planner.scripts.append([Fail(anthropic_events.STOPPED)])
    done = await play(run, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 2
    assert f"{TAG} {text.ended_after('refused', 0)}" in done.err
    assert [r["end"] for r in run.records() if r.get("event") == "turn_end"] == ["refused"]


async def test_a_refusal_after_a_verified_line_is_never_re_planned() -> None:
    run = live_rig()
    planner = Turns(["tap e8"])
    planner.scripts[0] = [Text("tap e8\n"), Fail(anthropic_events.STOPPED)]
    done = await play(run, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 1


async def test_a_provider_error_in_the_re_planned_turn_ends_the_run() -> None:  # T7b
    run = live_rig(results=[FAILED])
    planner = Turns(["tap e8"])
    planner.scripts.append([Fail("model went away")])
    done = await play(run, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 2


@pytest.mark.parametrize("second", [FAILED, ("refused", "stale")])
async def test_a_refusal_racing_a_failed_step_wins(second: tuple[str, str]) -> None:  # T7c, Rev 2 R2
    rig_ = live_rig(act_timeout_s=5.0, results=[NO_REPLY] * 8)
    r = start(Gated(rig_.session._clock), rig=rig_)  # type: ignore[arg-type]
    provider = r.provider
    await until(lambda: provider.requests != [])
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    answer(r, 0)
    provider.chunk("tap e9\n")
    await until(lambda: len(r.acts()) == 2)
    provider.fail(anthropic_events.STOPPED)  # recorded while line 2's act is in flight
    await until(lambda: provider.closed)
    await settle(20)
    answer(r, 1, *second)
    got = await r.outcome()
    assert got.code == text.EXIT_TURN and len(provider.requests) == 1
    assert f"{TAG} {text.ended_after('refused', 2)}" in r.err


# --- T8, T9: stop and replacement win -----------------------------------------------------------------------


async def test_stop_after_a_failed_step_never_re_plans() -> None:
    run = live_rig(results=[FAILED])
    run.link.after_act[0] = lambda: run.session.stop_switch.stop("gesture")
    planner = Turns(["tap e8"], ["tap e9"])
    done = await play(run, planner)
    assert done.code == text.EXIT_STOPPED and len(planner.requests) == 1 and acted(run) == ["e8"]


async def test_a_replaced_task_never_re_plans() -> None:
    run = live_rig(results=[FAILED])

    def replace() -> None:
        run.session.replaced = True

    run.link.after_act[0] = replace
    planner = Turns(["tap e8"], ["tap e9"])
    done = await play(run, planner)
    assert done.code != text.EXIT_OK and len(planner.requests) == 1


async def test_a_replaced_refusal_ends_the_run() -> None:
    run = live_rig(results=[("refused", "replaced")])
    planner = Turns(["tap e8"], ["tap e9"])
    done = await play(run, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == 1


# --- T10, T11: the run is bounded; one summary and cost per call --------------------------------------------


def growing(i: int, body: Any) -> Any:
    """Every observe shows one more row than the one before (a busy app: always a net change)."""
    extra = [element(f"e{100 + k}", "AXStaticText", f"row {k}") for k in range(i)]
    return body.model_copy(
        update={"elements": [*body.elements, *(type(body.elements[0]).model_validate(e) for e in extra)]}
    )


async def test_the_run_stops_at_the_step_cap(monkeypatch: pytest.MonkeyPatch) -> None:  # F068: step cap
    monkeypatch.setattr(
        progress_watch, "NO_PROGRESS_TURNS", 99
    )  # web-act: the cap itself, not the loop check
    run = live_rig(change=growing)
    planner = Turns(["tap e8", "tap e9"])
    done = await play(run, planner)
    assert done.code == text.EXIT_TURN and len(planner.requests) == MAX_STEPS // 2  # two steps per turn
    assert any(line.startswith(f"{TAG} partly done: stopped after {MAX_STEPS} steps.") for line in done.out)


async def test_one_summary_and_a_cost_per_planner_call() -> None:
    run = live_rig(results=[OK, FAILED])
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    humans = [line for line in done.out if not line.startswith("{")]
    assert sum(" steps: " in line for line in humans) == 1
    assert sum("estimate" in line for line in humans) == 1
    assert len([s for s in run.spans.rows if s.get("span") == "cost"]) == 2


# --- evaluator LOWs (M17, M19) ------------------------------------------------------------------------------


@pytest.mark.parametrize("cause", [FAILED, ("refused", "stale")], ids=["retry", "stale"])
async def test_end_turn_runs_once_per_re_plan(
    monkeypatch: pytest.MonkeyPatch, cause: tuple[str, str]
) -> None:
    """M17: `session.end_turn()` runs once per Stale and per Retry re-plan, plus once at the run's end."""
    run = live_rig(results=[cause, OK])
    calls: list[int] = []
    real = run.session.end_turn

    def spy() -> None:
        calls.append(1)
        real()

    monkeypatch.setattr(run.session, "end_turn", spy)
    planner = Turns(["tap e8"], ["tap e9"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK, done.err
    assert len(planner.requests) == 2 and len(calls) == 2  # one re-plan + run_turn's own finally


class StopOnClose(Turns):
    """A planner whose stream, when it is closed during request `at`, raises the stop (a stop that lands
    while the turn's feed is being closed after a failed step)."""

    def __init__(self, switch: Any, at: int, *scripts: Any) -> None:
        super().__init__(*scripts)
        self.switch, self.at = switch, at

    async def stream(self, request: Any) -> Any:
        try:
            async for chunk in super().stream(request):
                yield chunk
        finally:
            if len(self.requests) == self.at:
                self.switch.stop("gesture")


async def test_a_stop_from_the_feed_close_wins_over_the_pause() -> None:
    """M19: the third failure would pause (exit 11); a stop raised by the provider's close wins (exit 15)."""
    run = live_rig(results=[FAILED, FAILED, FAILED])
    planner = StopOnClose(run.session.stop_switch, 3, ["tap e8"])
    planner.scripts = [[Text("tap e8\n"), Stall()]]
    done = await play(run, planner)
    assert done.code == text.EXIT_STOPPED, done.err
    assert paused(run) == [] and len(planner.requests) == 3 and len(acted(run)) == 3
