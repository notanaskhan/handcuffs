"""F061 live-path tests (docs/sprints/F061.md § 3 T9-T20, Rev 2 § 11.3-11.12): every sent act gets one outcome
record; unverifiable steps get one step observe and one step_done check; the run gets one summary.

step_support rig: an armed Live `hc run` with the real Gate, Dispatcher, tickets and ActSender; a fake client
(StepLink) answering observes and acts by script; a fake planner; a fake decisions model.
"""

import json
import logging
from typing import Any

import pytest

from hc.providers.fake import Stall, Step, Text
from hc.session import run_text as text
from hc.wire.observe import ObservationBody, Window
from unit.safety.stage_support import lift_pre_undo_guard
from unit.session.step_support import NO_REPLY, ROWS, Turns, live_rig, play
from unit.session.verify_support import (
    FIELD,
    STALE,
    TAG,
    Decisions,
    kind,
    opaque,
    outcomes,
    rig,
    step_spans,
    summaries,
    summary_records,
)


@pytest.fixture(autouse=True)
def _undo_guard_lifted(monkeypatch: pytest.MonkeyPatch) -> None:
    """F062: these Live tests are about other defences; the pre-undo guard has its own tests."""
    lift_pre_undo_guard(monkeypatch, "com.apple.Notes")


pytestmark = pytest.mark.asyncio

# --- T9 (F061-1): AX success + unchanged read-back -> failed ---------------------------------------------


async def test_a_lying_success_is_recorded_failed() -> None:
    run = rig([("failed", "no_effect")], rows=[*ROWS, FIELD])
    done = await play(run, ['put e2 "milk"', "tap e8"])
    assert done.code == text.EXIT_OK, done.err  # F067: a failed step re-plans (here an empty turn)
    assert kind(run) == [("failed", "no_effect", "maybe", "not_done")]
    [record] = outcomes(run)
    assert record["verb"] == "put" and record["app"] == "com.apple.Notes" and record["agent"] == "agt_cli"
    assert run.session.outcomes.counts("agt_cli", "com.apple.Notes") == {"failed": 1}
    assert len(run.link.act_messages()) == 1
    # the turn's and the step's, then (F067) turn 2's own look: no after-observe
    assert [m.body.step for m in run.link.observe_messages()] == [False, True, False]
    assert step_spans(run) == []
    assert summaries(run) == [f"{TAG} steps: 1 not done"]


# --- T10-T12 (F061-2): unverifiable on an opaque app -------------------------------------------------------


async def test_unverifiable_on_an_opaque_app_is_marked_and_summarised() -> None:
    run = rig([("unverifiable", None)], change=opaque)
    done = await play(run, ["tap e8", "tap e9"])
    assert done.code == text.EXIT_OK  # F067: unverifiable re-plans (an empty turn 2 with its own look)
    steps = [m.body.step for m in run.link.observe_messages()]
    assert steps == [False, True, True, False]  # one after-observe
    assert [s["outcome"] for s in step_spans(run)] == ["offline"]
    assert kind(run) == [("unverifiable", None, "maybe", "unverified")]
    assert outcomes(run)[0]["judged_source"] == "default"
    assert summaries(run) == [f"{TAG} steps: 1 couldn't check"]
    assert len(run.link.act_messages()) == 1


async def test_a_model_done_is_judged_done_never_checked() -> None:
    decider = Decisions(Text("done"))
    run = rig([("unverifiable", None)], change=opaque, decider=decider)
    done = await play(run, ["tap e8", "tap e9"])
    # the turn still ends (M20); F067: the run re-plans (an empty turn 2), never resends
    assert done.code == text.EXIT_OK and len(run.link.act_messages()) == 1
    assert kind(run) == [("unverifiable", None, "maybe", "judged_done")]
    assert outcomes(run)[0]["judged_source"] == "model"
    assert summaries(run) == [f"{TAG} steps: 1 judged done (not checked)"]
    [record] = summary_records(run)
    assert record["checked"] == 0 and record["judged_done"] == 1
    assert len(decider.step_requests()) == 1


@pytest.mark.parametrize(
    ("answer", "judged", "source"),
    [(Text("not_done"), "not_done", "model"), (Text("unsure"), "unverified", "default"),
     (Text("certainly"), "unverified", "default"), (Stall(), "unverified", "default")],
)  # fmt: skip
async def test_other_model_answers(answer: Step, judged: str, source: str) -> None:
    run = rig([("unverifiable", None)], decider=Decisions(answer))
    await play(run, ["tap e8"])
    [record] = outcomes(run)
    assert (record["judged"], record["judged_source"]) == (judged, source)


# --- T13 + T34: privacy and the model exemption ------------------------------------------------------------

MARKERS = ("VALUE-MARKER", "TITLE-MARKER", "READBACK-MARKER", "TYPED-MARKER")


def marked(_i: int, body: ObservationBody) -> ObservationBody:
    rows = [e.model_copy(update={"value": "VALUE-MARKER"}) if e.ref == "e2" else e for e in body.elements]
    window = Window(title="TITLE-MARKER", frame=body.window.frame) if body.window else None
    return body.model_copy(update={"elements": rows, "window": window})


@pytest.mark.parametrize("script", [["tap e8"], ['put e2 "TYPED-MARKER"']])
async def test_no_screen_text_reaches_the_decisions_model_or_any_output(
    script: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    decider = Decisions(Text("done"))
    run = rig([("unverifiable", None)], change=marked, decider=decider, rows=[*ROWS, FIELD])
    run.link.readback = "READBACK-MARKER"
    await play(run, script)
    assert outcomes(run), run.printed
    asked = "\n".join(r.system + r.prompt for r in decider.step_requests())
    ours = "\n".join(json.dumps(r) for r in run.records() if r.get("event") in ("outcome", "summary"))
    for marker in MARKERS:
        assert marker not in asked and marker not in ours
        assert marker not in repr(run.spans.rows)
        assert marker not in caplog.text
        if marker != "TYPED-MARKER":  # the typed text is the planner's own; the acting line shows it (F049)
            assert marker not in "\n".join(run.printed)
    # M19: the target's label (e8 "Bold", e2 "Name"; a made-up label would be denied by the label stage) may
    # go to the decisions model, never into our records
    assert "Bold" not in ours and "Name" not in ours
    if script == ["tap e8"]:
        assert "value=none" in asked and "window title=none" in asked
        assert "target: Bold" in asked  # the target's label is risk.v1's field too (allowed)


@pytest.mark.parametrize(
    ("script", "rows", "private"),
    [(['put e2 "milk"'], [*ROWS, FIELD], False),
     (["keys cmd+n"], [*ROWS, FIELD], False),
     (["tap e8"], None, True)],
)  # fmt: skip
async def test_exempt_actions_never_ask_the_model(script: list[str], rows: Any, private: bool) -> None:
    decider = Decisions(Text("done"))
    run = rig([("unverifiable", None)], decider=decider, rows=rows, private=private)
    await play(run, script)
    [record] = outcomes(run)
    assert decider.step_requests() == []
    assert (record["judged"], record["judged_source"]) == ("unverified", "default")


async def test_a_secure_target_is_exempt() -> None:
    from hc.core.action import Verb
    from hc.decide.from_action import TargetText
    from hc.session.verify_step import model_exempt
    from unit.session.run_support import action

    run = rig([])
    tap = action(Verb.TAP, None)
    assert model_exempt(tap, TargetText(label="Show", secure=True), run.session)
    assert not model_exempt(tap, TargetText(label="Show"), run.session)
    assert model_exempt(action(Verb.PUT, None, text="x"), TargetText(label="Name"), run.session)


async def test_a_plain_tap_asks_the_model_once() -> None:
    decider = Decisions(Text("not_done"))
    run = rig([("unverifiable", None)], decider=decider)
    await play(run, ["tap e8"])
    assert len(decider.step_requests()) == 1


# --- T14 + T26: stops ---------------------------------------------------------------------------------------


async def test_a_stop_after_the_act_skips_the_check() -> None:
    run = rig([NO_REPLY], decider=Decisions())
    run.link.after_act[0] = lambda: run.session.stop_switch.stop("gesture")
    done = await play(run, ["tap e8", "tap e9"])
    assert done.code == 15
    assert kind(run) == [("unverifiable", "stopped", "maybe", "unverified")]
    assert run.link.types().count("observe") == 2 and step_spans(run) == []
    assert summaries(run) == [f"{TAG} steps: 1 couldn't check"]


# --- T15: keys --------------------------------------------------------------------------------------------


async def test_keys_verified_is_sent_not_checked_and_the_turn_goes_on() -> None:
    run = rig([("verified", None), STALE], rows=[*ROWS, FIELD])
    planner = Turns(["keys cmd+n", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK, done.err
    assert kind(run)[0] == ("unverifiable", "no_readback", "maybe", "unverified")
    assert outcomes(run)[0]["judged_source"] is None  # M23: no check ran for a posted key
    assert step_spans(run) == []
    assert "1 step(s) of this task are done so far" in planner.requests[1].prompt  # M18: m still counts keys
    assert summaries(run) == [f"{TAG} steps: 1 checked; 1 sent, not checked; 1 refused"]
    assert summary_records(run)[0]["sent_not_checked"] == 1 and summary_records(run)[0]["unverified"] == 0


# --- T17, T18, T19, T20 -------------------------------------------------------------------------------------


async def test_stale_still_re_plans_and_the_summary_prints_once() -> None:
    run = rig([STALE, STALE, ("verified", None)])
    planner = Turns(["tap e8", "tap e9"], ["tap e12", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK, done.err
    refused, checked = ("refused", "stale", "none", "refused"), ("verified", None, "changed", "checked")
    assert kind(run) == [refused, refused, checked]
    assert summaries(run) == [f"{TAG} steps: 1 checked; 2 refused"]
    last = max(i for i, line in enumerate(run.printed) if "outcome" in line)
    assert run.printed.index(summaries(run)[0]) > last


async def test_the_verified_path_adds_nothing() -> None:
    run = rig([("verified", None)])
    await play(run, ["tap e8"])
    assert run.link.types() == ["observe", "observe", "act"]
    assert step_spans(run) == [] and kind(run) == [("verified", None, "changed", "checked")]
    assert summaries(run) == [f"{TAG} steps: 1 checked"]


async def test_rehearsal_records_nothing() -> None:
    run = live_rig(live=False)
    await play(run, ["tap e8"])
    assert outcomes(run) == [] and summaries(run) == [] and summary_records(run) == []


ANSWERS = [("verified", None), ("failed", "no_effect"), ("failed", "unsupported"), ("unverifiable", None),
           ("refused", "secure_field"), ("refused", "stale"), NO_REPLY]  # fmt: skip


@pytest.mark.parametrize("answer", ANSWERS)
async def test_no_extra_act_is_ever_sent(answer: tuple[str, str | None]) -> None:
    run = rig([answer], decider=Decisions(Text("done")))
    await play(run, Turns(["tap e8", "tap e9"], ["tap e12"]))
    acts = run.link.act_messages()
    # F067: failed and unverifiable re-plan too (e12 in turn 2); secure_field and no answer end the run
    lines_sent = 1 if answer in (("refused", "secure_field"), NO_REPLY) else 2
    assert len(acts) == lines_sent
    assert len({a.body.action_id for a in acts}) == len(acts)
    assert run.session.acts is not None and len(run.session.acts.outbox) == 0
