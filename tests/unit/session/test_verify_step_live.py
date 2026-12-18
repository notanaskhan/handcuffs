"""F061 live-path tests (docs/sprints/F061.md § 3 T9-T20, Rev 2 § 11.3-11.12): every sent act gets one outcome
record; unverifiable steps get one step observe and one step_done check; the run gets one summary.

step_support rig: an armed Live `hc run` with the real Gate, Dispatcher, tickets and ActSender; a fake client
(StepLink) answering observes and acts by script; a fake planner; a fake decisions model.
"""

import asyncio
import json
import logging
from typing import Any

import pytest

from hc.act.dispatcher import Dispatched
from hc.providers.base import ProviderRequest
from hc.providers.fake import FakeProvider, Stall, Step, Text
from hc.session import run_text as text
from hc.session.decisions_wiring import DecisionRoute
from hc.wire.observe import ObservationBody, Window
from unit.session.run_support import element
from unit.session.step_support import NO_REPLY, ROWS, LiveRun, Turns, live_rig, play

pytestmark = pytest.mark.asyncio
STALE = ("refused", "stale")
TAG = "[cli · Notes]"
FIELD = element("e2", "AXTextField", "Name", flags=("enabled", "focused", "editable"))


class Decisions(FakeProvider):
    """The decisions model: `step` answers step_done.v1; every risk.v1 question gets no_risk."""

    name = "fake"
    url_hash = None

    def __init__(self, step: Step | None = None) -> None:
        super().__init__([])
        self.step = step if step is not None else Text("done")
        self.requests: list[ProviderRequest] = []

    def stream(self, request: ProviderRequest) -> Any:
        self.requests.append(request)
        asked_step = "template: step_done.v1" in request.prompt
        return FakeProvider([self.step if asked_step else Text("no_risk")]).stream(request)

    def step_requests(self) -> list[ProviderRequest]:
        return [r for r in self.requests if "template: step_done.v1" in r.prompt]


def rig(results: list[tuple[str, str | None]], *, decider: Decisions | None = None, change: Any = None,
        rows: list[dict[str, Any]] | None = None, private: bool = False) -> LiveRun:  # fmt: skip
    route = None if decider is None else DecisionRoute(decider, "fake-decider")
    return live_rig(results=results, change=change, rows=rows, private=private, decisions=route)


def outcomes(run: LiveRun) -> list[dict[str, Any]]:
    return [r for r in run.records() if r.get("event") == "outcome"]


def summaries(run: LiveRun) -> list[str]:
    return [line for line in run.printed if not line.startswith("{") and " steps: " in line]


def summary_records(run: LiveRun) -> list[dict[str, Any]]:
    return [r for r in run.records() if r.get("event") == "summary"]


def step_spans(run: LiveRun) -> list[dict[str, Any]]:
    return [s for s in run.spans.rows if s.get("span") == "decision_step_done"]


def opaque(_i: int, body: ObservationBody) -> ObservationBody:
    return body.model_copy(update={"capability": "opaque"})


def picked(want: dict[int, bool], ref: str = "e8") -> Any:
    """Observe i shows `ref` selected or not, as `want[i]` says."""

    def change(i: int, body: ObservationBody) -> ObservationBody:
        if i not in want:
            return body
        rows = []
        for e in body.elements:
            flags = [f for f in e.flags if f != "selected"] + (["selected"] if e.ref == ref and want[i] else [])
            rows.append(e.model_copy(update={"flags": flags}) if e.ref == ref else e)
        return body.model_copy(update={"elements": rows})

    return change


def kind(run: LiveRun) -> list[tuple[str, str | None, str, str]]:
    return [(r["kind"], r["cause"], r["effect"], r["judged"]) for r in outcomes(run)]


# --- T9 (F061-1): AX success + unchanged read-back -> failed -------------------------------------------------


async def test_a_lying_success_is_recorded_failed() -> None:
    run = rig([("failed", "no_effect")], rows=[*ROWS, FIELD])
    done = await play(run, ['put e2 "milk"', "tap e8"])
    assert done.code == text.EXIT_TURN, done.err
    assert kind(run) == [("failed", "no_effect", "maybe", "not_done")]
    [record] = outcomes(run)
    assert record["verb"] == "put" and record["app"] == "com.apple.Notes" and record["agent"] == "agt_cli"
    assert run.session.outcomes.counts("agt_cli", "com.apple.Notes") == {"failed": 1}
    assert len(run.link.act_messages()) == 1
    assert run.link.types().count("observe") == 2  # the turn's and the step's: no after-observe
    assert step_spans(run) == []
    assert summaries(run) == [f"{TAG} steps: 1 not done"]


# --- T10-T12 (F061-2): unverifiable on an opaque app -------------------------------------------------------


async def test_unverifiable_on_an_opaque_app_is_marked_and_summarised() -> None:
    run = rig([("unverifiable", None)], change=opaque)
    done = await play(run, ["tap e8", "tap e9"])
    assert done.code == text.EXIT_TURN
    assert [m.body.step for m in run.link.observe_messages()] == [False, True, True]  # one after-observe
    assert [s["outcome"] for s in step_spans(run)] == ["offline"]
    assert kind(run) == [("unverifiable", None, "maybe", "unverified")]
    assert outcomes(run)[0]["judged_source"] == "default"
    assert summaries(run) == [f"{TAG} steps: 1 couldn't check"]
    assert len(run.link.act_messages()) == 1


async def test_a_model_done_is_judged_done_never_checked() -> None:
    decider = Decisions(Text("done"))
    run = rig([("unverifiable", None)], change=opaque, decider=decider)
    done = await play(run, ["tap e8", "tap e9"])
    assert done.code == text.EXIT_TURN and len(run.link.act_messages()) == 1  # the turn still ends (M20)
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
    rows = [e.model_copy(update={"value": "VALUE-MARKER"}) if e.ref in ("e8", "e2") else e for e in body.elements]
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
    for marker in MARKERS:
        assert marker not in asked
        assert marker not in "\n".join(run.printed)
        assert marker not in repr(run.spans.rows)
        assert marker not in caplog.text
    if script == ["tap e8"]:
        assert "value=none" in asked and "window title=none" in asked


@pytest.mark.parametrize(
    ("script", "rows", "private"),
    [(['put e2 "milk"'], [*ROWS, FIELD], False),
     (["keys cmd+b"], [*ROWS, FIELD], False),
     (["tap e3"], [*ROWS, element("e3", "AXButton", "Show", secure=True)], False),
     (["tap e8"], None, True)],
)  # fmt: skip
async def test_exempt_actions_never_ask_the_model(script: list[str], rows: Any, private: bool) -> None:
    decider = Decisions(Text("done"))
    run = rig([("unverifiable", None)], decider=decider, rows=rows, private=private)
    await play(run, script)
    [record] = outcomes(run)
    assert decider.step_requests() == []
    assert (record["judged"], record["judged_source"]) == ("unverified", "default")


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
    planner = Turns(["keys cmd+b", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK, done.err
    assert kind(run)[0] == ("unverifiable", "no_readback", "maybe", "unverified")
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
    assert kind(run) == [("refused", "stale", "none", "refused")] * 2 + [("verified", None, "changed", "checked")]
    assert summaries(run) == [f"{TAG} steps: 1 checked; 2 refused"]
    assert run.printed.index(summaries(run)[0]) > max(i for i, line in enumerate(run.printed) if "outcome" in line)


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
    lines_sent = 2 if answer[0] == "verified" else (2 if answer == ("refused", "stale") else 1)
    assert len(acts) == lines_sent
    assert len({a.body.action_id for a in acts}) == len(acts)
    assert run.session.acts is not None and len(run.session.acts.outbox) == 0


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


class Broken(Turns):
    async def stream(self, request: ProviderRequest) -> Any:
        if self.requests:
            self.requests.append(request)
            raise RuntimeError("planner blew up")
        async for chunk in super().stream(request):
            yield chunk


async def test_an_internal_error_prints_one_summary() -> None:
    run = rig([("verified", None), STALE])
    done = await play(run, Broken(["tap e8", "tap e9"]))
    assert done.code == text.EXIT_TURN and text.INTERNAL in done.err
    assert summaries(run) == [f"{TAG} steps: 1 checked; 1 refused"]


# --- T33: a lost client, and the bound on the after-observe ------------------------------------------------


async def test_a_lost_client_gets_no_after_observe() -> None:
    run = rig([("unverifiable", None)])
    run.link.after_act[0] = run.link.lost.set
    await play(run, ["tap e8"])
    assert run.link.types().count("observe") == 2
    assert kind(run) == [("unverifiable", None, "maybe", "unverified")]


async def test_the_after_observe_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    from hc.session import verify_step
    from hc.decide.check import ABANDON_S, DEFAULT_TIMEOUT_S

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
    gone = lambda i, b: b.model_copy(update={"elements": [e for e in b.elements if e.ref != "e8"]}) if i == 2 else b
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
        update={"body": act.body.model_copy(update={"action_id": "act_" + "f" * 24})})
    action = probe_action()
    run.session.outcomes.begin_run()
    await verify_step.settle(run.session, io, action, Dispatched(None, "ready", sent=True, status="verified",
                                                                 act=other, act_us=5))  # fmt: skip
    await verify_step.settle(run.session, io, probe_action(), Dispatched(None, "ready", sent=True,
                                                                         status="verified"))  # fmt: skip
    await verify_step.settle(run.session, io, probe_action(), Dispatched(None, "ready", sent=True, act=act,
                                                                         bring=object(), status="verified"))  # type: ignore[arg-type]  # fmt: skip
    records = [json.loads(line) for line in io_lines if line.startswith("{")]
    assert [(r["kind"], r["cause"]) for r in records if r["event"] == "outcome"] == [("unverifiable", "unbound")]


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
