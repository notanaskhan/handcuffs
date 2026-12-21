"""F067 plan_stale between lines (docs/sprints/F067.md § 2.3, § 3 P1-P9, Rev 2 R1, R6): in armed Live, an act
step after an earlier sent act (or after a wait) whose step observation shows a structural change asks
`plan_stale` before the gate; `stale` (and every default) refuses with `deny.plan_stale` and re-plans."""

import re
from typing import Any

import pytest

from hc.decide.answers import TEMPLATE_PLAN_STALE, StaleAnswer
from hc.decide.checks import CheckResult
from hc.providers.base import ProviderRequest
from hc.providers.fake import FakeProvider, Text
from hc.session import run_text as text
from hc.session.decisions_wiring import DecisionRoute
from hc.session.stale_lines import PLAN_STALE
from hc.wire.observe import Element, ObservationBody
from unit.session.run_support import CANARY, element
from unit.session.step_support import ROWS, LiveRun, Turns, at, live_rig, play

pytestmark = pytest.mark.asyncio
TAG = "[cli · Notes]"
NOTE = re.compile(r"Your previous plan stopped before its step (\d+) because the screen changed\. (\d+) step")
FIELD = element("e2", "AXTextField", "Name", flags=("enabled", "editable"))


class Decider(FakeProvider):
    """The decisions model: plan_stale.v1 gets `stale_answer`; anything else no_risk / done."""

    name = "fake"
    url_hash = None

    def __init__(self, stale_answer: str) -> None:
        super().__init__([])
        self.answer = stale_answer
        self.requests: list[ProviderRequest] = []

    def stream(self, request: ProviderRequest) -> Any:
        self.requests.append(request)
        if "template: plan_stale.v1" in request.prompt:
            return FakeProvider([Text(self.answer)]).stream(request)
        return FakeProvider([Text("no_risk" if "risk.v1" in request.prompt else "done")]).stream(request)

    def stale_requests(self) -> list[ProviderRequest]:
        return [r for r in self.requests if "template: plan_stale.v1" in r.prompt]


def routed(answer: str, **kw: Any) -> tuple[LiveRun, Decider]:
    decider = Decider(answer)
    return live_rig(decisions=DecisionRoute(decider, "fake-decider"), **kw), decider


def sheet(body: ObservationBody, n: int = 3) -> ObservationBody:
    extra = [Element.model_validate(element(f"e{40 + i}", "AXButton", f"Sheet {i}")) for i in range(n)]
    return body.model_copy(update={"elements": [*body.elements, *extra]})


def retitled(body: ObservationBody) -> ObservationBody:
    window = body.window.model_copy(update={"title": "Another document"}) if body.window else None
    return body.model_copy(update={"window": window})


def stale_spans(run: LiveRun) -> list[str]:
    return [s["outcome"] for s in run.spans.rows if s.get("span") == "decision_plan_stale"]


def acted(run: LiveRun) -> list[str]:
    return [a.body.target.ref for a in run.link.act_messages()]


def notes(planner: Turns) -> list[tuple[int, int]]:
    out = []
    for request in planner.requests[1:]:
        match = NOTE.search(request.prompt)
        assert match is not None
        out.append((int(match.group(1)), int(match.group(2))))
    return out


# observes: 0 turn · 1 step (line 1) · 2 step (line 2) · 3 turn 2 · 4 step ...


async def test_a_sheet_after_line_1_refuses_line_2_and_re_plans() -> None:  # P1
    run = live_rig(change=at(2, sheet))
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK, done.err
    assert run.denied_rules() == [PLAN_STALE] and acted(run) == ["e8", "e12"]
    assert stale_spans(run) == ["offline"] and notes(planner) == [(2, 1)]
    turn1 = str(planner.requests[0].turn)
    gated = [r["line_no"] for r in run.records() if r.get("turn") == turn1 and r.get("event") != "denied"]
    assert gated == [1]  # line 2 was refused before the gate: no decision, no ticket
    assert f"{TAG} {text.retrying('changed', 2, 1)}" in done.err


def calculator(i: int, body: ObservationBody) -> ObservationBody:
    """The display row's value (a fingerprint input for a static text, ADR 0008) changes on every observe."""
    row = element("e1", "AXStaticText", None, value=str(i), fp=f"fp_{0xF000 + i:016x}")
    display = Element.model_validate(row)
    return body.model_copy(update={"elements": [display, *body.elements]})


async def test_a_calculator_like_turn_runs_in_one_turn_offline() -> None:  # P2 (Rev 2 R1)
    run = live_rig(change=calculator)
    planner = Turns(["tap e8", "tap e9", "tap e8", "tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK and len(planner.requests) == 1
    assert acted(run) == ["e8", "e9", "e8", "e12"] and stale_spans(run) == []


async def test_a_title_change_is_stale_by_the_heuristic() -> None:  # P3
    run, decider = routed("fresh", change=at(2, retitled))
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK and run.denied_rules() == [PLAN_STALE]
    assert stale_spans(run) == ["heuristic"] and decider.stale_requests() == []


async def test_a_routed_fresh_lets_line_2_go_on() -> None:  # P4
    run, decider = routed("fresh", change=at(2, sheet))
    planner = Turns(["tap e8", "tap e9"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK and acted(run) == ["e8", "e9"] and len(planner.requests) == 1
    assert len(decider.stale_requests()) == 1


@pytest.mark.parametrize("answer", ["stale", "unsure", "maybe so"])
async def test_every_other_routed_answer_refuses(answer: str) -> None:  # P4
    run, _ = routed(answer, change=at(2, sheet))
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert run.denied_rules() == [PLAN_STALE] and acted(run) == ["e8", "e12"] and done.code == text.EXIT_OK


async def test_an_answer_bound_to_another_action_refuses() -> None:  # P4
    run = live_rig(change=at(2, sheet))

    class Checks:
        async def plan_stale(self, question: Any) -> CheckResult:
            return CheckResult(template=TEMPLATE_PLAN_STALE, answer=StaleAnswer.FRESH, source="model",
                               bound_to="act_somethingelse0000000000")  # fmt: skip

    run.session.checks = Checks()  # type: ignore[assignment]
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    await play(run, planner)
    assert run.denied_rules() == [PLAN_STALE]


@pytest.mark.parametrize("line", ['put e2 "hi"', "keys cmd+b"])
async def test_exempt_actions_never_reach_the_model(line: str) -> None:  # P5
    run, decider = routed("fresh", change=at(2, sheet), rows=[*ROWS, FIELD])
    planner = Turns(["tap e8", line], ["tap e12"])
    await play(run, planner)
    assert decider.stale_requests() == [] and PLAN_STALE in run.denied_rules()


async def test_the_first_act_step_of_a_turn_is_not_checked() -> None:  # P6
    run = live_rig(change=at(1, sheet))
    planner = Turns(["tap e8"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK and acted(run) == ["e8"] and stale_spans(run) == []


async def test_a_re_planned_turn_starts_with_nothing_acted() -> None:  # P6
    run = live_rig(results=[("failed", "no_effect")], change=lambda i, b: sheet(b) if i == 4 else b)
    planner = Turns(["tap e8"], ["tap e9"])  # turn 2: observe 3 is its turn look, 4 its first step
    done = await play(run, planner)
    assert done.code == text.EXIT_OK and acted(run) == ["e8", "e9"] and stale_spans(run) == []


async def test_after_a_wait_the_next_step_is_checked() -> None:  # P6b (Rev 2 R6)
    run = live_rig(change=at(1, sheet))
    planner = Turns(["wait 100", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert PLAN_STALE in run.denied_rules() and acted(run) == ["e12"], done.err


async def test_rehearsal_never_checks() -> None:  # P7
    run = live_rig(change=at(2, sheet), live=False)
    planner = Turns(["tap e8", "tap e9"])
    done = await play(run, planner)
    assert done.code == text.EXIT_OK and stale_spans(run) == [] and len(planner.requests) == 1
    assert not any("planning the rest again" in line for line in done.err)


async def test_a_stop_during_the_check_wins() -> None:  # P8
    run = live_rig(change=at(2, sheet))

    class Checks:
        async def plan_stale(self, question: Any) -> CheckResult:
            run.session.stop_switch.stop("gesture")
            return CheckResult(template=TEMPLATE_PLAN_STALE, answer=StaleAnswer.FRESH, source="model",
                               bound_to=question.bound_to)  # fmt: skip

    run.session.checks = Checks()  # type: ignore[assignment]
    planner = Turns(["tap e8", "tap e9"], ["tap e12"])
    done = await play(run, planner)
    assert done.code == text.EXIT_STOPPED and acted(run) == ["e8"] and len(planner.requests) == 1


async def test_the_question_carries_no_value_or_title() -> None:  # P9
    rows = [*ROWS, element("e20", "AXStaticText", None, value=CANARY)]

    def titled(i: int, body: ObservationBody) -> ObservationBody:
        window = body.window.model_copy(update={"title": f"Doc {CANARY}"}) if body.window else None
        body = body.model_copy(update={"window": window})
        return sheet(body) if i == 2 else body

    run, decider = routed("fresh", change=titled, rows=rows)
    await play(run, Turns(["tap e8", "tap e9"]))
    (asked,) = decider.stale_requests()
    assert CANARY not in asked.prompt and CANARY not in asked.system
