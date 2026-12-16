"""F017: safety gate pipeline skeleton (docs/sprints/F017.md, rev 2)."""

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

from hc.core.action import Action, IntentClass, Verb
from hc.core.clock import FakeClock
from hc.core.ids import ActionId, AgentId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import Gate, GateContext, GateInputError, Mode, Outcome, StageResult
from hc.safety.intent import TargetInfo
from hc.safety.stages import AlwaysConfirmStage, default_stages, is_english

ROOT = Path(__file__).parents[3]
AGENT = AgentRef(id=AgentId("agt_1"), name="A")
APP = AppRef(bundle_id="com.apple.Mail", pid=1, name="Mail")
OC = Outcome


class Stub:
    def __init__(self, **targets: TargetInfo) -> None:
        self.targets = targets

    def resolve(self, ref: str) -> TargetInfo | None:
        return self.targets.get(ref)

    def focused(self) -> TargetInfo | None:
        return None


def action(verb: Verb = Verb.TAP, target: str | None = "e1", **kw: Any) -> Action:
    return Action(id=ActionId.new(), agent=AGENT, app=APP, verb=verb, target=target, **kw)


def ctx(mode: Mode = Mode.LIVE, lang: str | None = "en", **targets: TargetInfo) -> GateContext:
    return GateContext(resolver=Stub(**targets), mode=mode, ui_language=lang)


class Fixed:
    def __init__(self, outcome: Outcome, *rule_ids: str, name: str = "fixed", log: list[str] | None = None):
        self.result, self.name, self.log = StageResult(outcome, rule_ids), name, log

    def __call__(self, a: Action, c: GateContext) -> StageResult:
        if self.log is not None:
            self.log.append(self.name)
        return self.result


def decide(stages: list[Any], c: GateContext | None = None, a: Action | None = None) -> Any:
    return asyncio.run(Gate(stages).decide(a or action(), c or ctx()))


def test_most_restrictive_wins() -> None:
    d = decide([Fixed(OC.ALLOW), Fixed(OC.CONFIRM_MUST, "x.must"), Fixed(OC.ALLOW)])
    assert (d.outcome, d.rule_ids) == (OC.CONFIRM_MUST, ("x.must",))
    assert decide([Fixed(OC.CONFIRM_HEADS_UP, "x.heads"), Fixed(OC.ALLOW)]).outcome is OC.CONFIRM_HEADS_UP


def test_deny_anywhere_wins_and_its_rule_id_comes_first() -> None:
    d = decide([Fixed(OC.CONFIRM_MUST, "x.must"), Fixed(OC.DENY, "x.deny"), Fixed(OC.ALLOW)])
    assert (d.outcome, d.rule_ids) == (OC.DENY, ("x.deny", "x.must"))


def test_every_stage_runs_in_order_even_after_a_deny() -> None:
    log: list[str] = []
    decide([Fixed(OC.DENY, "a.deny", name="a", log=log), Fixed(OC.ALLOW, name="b", log=log),
            Fixed(OC.ALLOW, name="c", log=log)])  # fmt: skip
    assert log == ["a", "b", "c"]


def test_rehearsal() -> None:
    reh = ctx(Mode.REHEARSAL)
    d = decide([Fixed(OC.ALLOW)], reh)
    assert (d.outcome, d.would, d.mode) == (OC.REHEARSE, OC.ALLOW, Mode.REHEARSAL)
    assert decide([Fixed(OC.CONFIRM_HEADS_UP, "x.h")], reh).would is OC.CONFIRM_HEADS_UP
    assert decide([Fixed(OC.CONFIRM_MUST, "x.m")], reh).would is OC.CONFIRM_MUST
    assert decide([Fixed(OC.DENY, "x.d")], reh).outcome is OC.DENY
    assert GateContext(resolver=Stub()).mode is Mode.REHEARSAL  # dry-run default


def test_live_keeps_outcomes() -> None:
    d = decide([Fixed(OC.CONFIRM_MUST, "x.m")])
    assert (d.outcome, d.would, d.mode) == (OC.CONFIRM_MUST, None, Mode.LIVE)


def test_decisions_carry_ids_agent_and_app() -> None:
    a = action()
    d = decide([Fixed(OC.ALLOW)], a=a)
    assert (d.action_id, d.agent, d.app) == (a.id, AGENT, APP)
    wire = json.loads((ROOT / "protocol/schema/defs.schema.json").read_text())["$defs"]["decision_id"][
        "pattern"
    ]
    ids = {decide([Fixed(OC.ALLOW)]).decision_id for _ in range(2000)}
    assert len(ids) == 2000
    assert all(re.fullmatch(r"dec_[0-9a-f]{24}", i) and re.search(wire, i) for i in ids)


class Boom:
    name = "boom"

    def __init__(self, exc: BaseException) -> None:
        self.exc = exc

    def __call__(self, a: Action, c: GateContext) -> StageResult:
        raise self.exc


@pytest.mark.parametrize("exc", [RuntimeError("leaked sk-ant-SECRET"), ValueError("x"), MemoryError()])
def test_a_raising_stage_denies_without_recording_its_message(exc: BaseException) -> None:
    d = decide([Fixed(OC.ALLOW), Boom(exc)])
    assert d.outcome is OC.DENY and d.rule_ids[0] == "gate.internal_error"
    assert not any("SECRET" in r for r in d.reasons) and "stage:boom" in d.reasons


@pytest.mark.parametrize("exc", [asyncio.CancelledError(), KeyboardInterrupt(), SystemExit()])
def test_cancellation_and_exits_propagate(exc: BaseException) -> None:
    with pytest.raises(type(exc)):
        decide([Boom(exc)])


@pytest.mark.parametrize(
    "bad",
    [None, "allow", StageResult(OC.REHEARSE, ("x.y",)), StageResult("deny", ("x.y",)),  # type: ignore[arg-type]
     StageResult(OC.DENY, ()), StageResult(OC.CONFIRM_MUST, ("Not A Rule",)), StageResult(OC.DENY, (5,)),  # type: ignore[arg-type]
     StageResult(OC.ALLOW, ["x.y"])],  # type: ignore[arg-type]
)  # fmt: skip
def test_malformed_stage_results_deny(bad: Any) -> None:
    d = decide([lambda a, c: bad])
    assert d.outcome is OC.DENY and d.rule_ids == ("gate.internal_error",)


def test_no_stages_denies() -> None:
    assert decide([]).rule_ids == ("gate.no_stages",)


@pytest.mark.parametrize("a, c", [("tap e1", ctx()), (action(), "ctx"), (None, None)])
def test_bad_input_raises_a_typed_error(a: Any, c: Any) -> None:
    with pytest.raises(GateInputError):
        asyncio.run(Gate([Fixed(OC.ALLOW)]).decide(a, c))


@pytest.mark.parametrize("mode", ["live", True, 1, None])
def test_mode_must_be_a_mode(mode: Any) -> None:
    with pytest.raises(TypeError):
        GateContext(resolver=Stub(), mode=mode)


def test_async_stages_and_fake_clock_elapsed() -> None:
    clock = FakeClock()

    async def slow(a: Action, c: GateContext) -> StageResult:
        clock.advance(7_000_000)
        return StageResult(OC.ALLOW)

    d = asyncio.run(Gate([slow], clock).decide(action(), ctx()))
    assert d.elapsed_ms == 7.0


def test_stages_are_copied() -> None:
    stages: list[Any] = [Fixed(OC.DENY, "x.d")]
    gate = Gate(stages)
    stages.clear()
    assert asyncio.run(gate.decide(action(), ctx())).outcome is OC.DENY


# --- AlwaysConfirmStage ------------------------------------------------------------------------------


def run_stage(a: Action, c: GateContext) -> Any:
    return asyncio.run(Gate([AlwaysConfirmStage()]).decide(a, c))


PINNED = [
    ("Send", "always_confirm.send"),
    ("Delete", "always_confirm.delete"),
    ("Pay", "always_confirm.spend"),
    ("Quit", "always_confirm.quit"),
]


@pytest.mark.parametrize(("label", "rule"), PINNED)
def test_always_confirm_rule_ids_are_pinned(label: str, rule: str) -> None:
    d = run_stage(action(), ctx(e1=TargetInfo("AXButton", label)))
    assert (d.outcome, d.rule_ids) == (OC.CONFIRM_MUST, (rule,))


def test_uncertain_cases_share_one_rule_id() -> None:
    for c in (ctx(), ctx(e1=TargetInfo("AXButton"))):  # unknown target, unlabelled icon
        assert run_stage(action(), c).rule_ids == ("always_confirm.uncertain",)


def test_plain_tap_in_english_is_allowed_and_intent_is_never_trusted() -> None:
    assert run_stage(action(), ctx(e1=TargetInfo("AXButton", "Open"))).outcome is OC.ALLOW
    lying = action(intent=IntentClass.READ)
    assert run_stage(lying, ctx(e1=TargetInfo("AXButton", "Send"))).outcome is OC.CONFIRM_MUST


@pytest.mark.parametrize("lang", ["fr", "fr-CA", "zh-Hans", "english", "", None, "en-"])
@pytest.mark.parametrize("role", ["AXButton", "AXGroup", "AXStaticText"])
def test_non_english_or_unknown_ui_confirms_every_press(lang: str | None, role: str) -> None:
    for a in (action(), action(Verb.PICK, args={"item": "Ouvrir"})):
        d = run_stage(a, ctx(lang=lang, e1=TargetInfo(role, "Ouvrir")))
        assert d.rule_ids == ("always_confirm.non_english_ui",)


@pytest.mark.parametrize("lang", ["en", "en-GB", "en_US", "EN-us"])
def test_english_variants(lang: str) -> None:
    assert is_english(lang)
    assert run_stage(action(), ctx(lang=lang, e1=TargetInfo("AXButton", "Open"))).outcome is OC.ALLOW


def test_reasons_never_carry_screen_text() -> None:
    d = run_stage(action(), ctx(e1=TargetInfo("AXButton", "Send zqxj-unique")))
    assert all("zqxj" not in r for r in d.reasons)


def test_default_stages_and_a_context_with_todays_fields() -> None:
    d = asyncio.run(Gate(default_stages()).decide(action(), GateContext(resolver=Stub(), ui_language="en")))
    assert d.outcome is OC.REHEARSE
