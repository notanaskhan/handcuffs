"""F017: the gate under hostile or broken stages, and focus read once (review findings)."""

import asyncio
from typing import Any

import pytest

from hc.core.action import Action, Verb
from hc.core.ids import ActionId
from hc.safety.gate import Gate, GateContext, Mode, Outcome, StageResult, allowed_live
from hc.safety.hard_deny import HardDenyStage
from hc.safety.hard_deny import default_rules as hard_rules
from hc.safety.intent import TargetInfo
from unit.safety.gate_support import (
    OC,
    Boom,
    Fixed,
    Stub,
    action,
    ctx,
    decide,
    run_stage,
)  # fmt: skip

# ADR 0066: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


def test_a_stage_flipping_the_context_to_live_still_rehearses() -> None:
    a = action()
    original = a.id

    def flip(act: Action, c: GateContext) -> StageResult:
        object.__setattr__(c, "mode", Mode.LIVE)
        object.__setattr__(act, "id", ActionId.new())
        return StageResult(OC.ALLOW)

    d = decide([flip], ctx(Mode.REHEARSAL), a)
    assert (d.outcome, d.mode, d.action_id) == (OC.REHEARSE, Mode.REHEARSAL, original)
    assert not allowed_live(d)


class Shifty(StageResult):
    reads = 0

    @property  # type: ignore[misc]
    def outcome(self) -> Outcome:  # type: ignore[override]
        Shifty.reads += 1
        return OC.DENY if Shifty.reads == 1 else OC.REHEARSE


def shifty() -> Shifty:
    obj = object.__new__(Shifty)
    object.__setattr__(obj, "rule_ids", ("x.y",))
    object.__setattr__(obj, "reasons", ())
    return obj


class ShiftyTuple(tuple[str, ...]):
    def __iter__(self) -> Any:
        return iter(("screen text SECRET",))


@pytest.mark.parametrize(
    "bad",
    [
        shifty(),
        StageResult(OC.DENY, ShiftyTuple(("x.y",))),
        StageResult(OC.ALLOW, (), ("Send the money now",)),
        StageResult(OC.ALLOW, (), ("x" * 97,)),
    ],
)
def test_subclasses_and_free_text_reasons_deny(bad: Any) -> None:
    d = decide([lambda a, c: bad])
    assert (d.outcome, d.rule_ids) == (OC.DENY, ("gate.internal_error",))
    assert not any("SECRET" in r or "money" in r for r in d.reasons)


def test_a_stage_whose_name_raises_still_gets_a_decision() -> None:
    class BadName:
        @property
        def name(self) -> str:
            raise RuntimeError("sk-SECRET")

        def __call__(self, a: Action, c: GateContext) -> StageResult:
            raise RuntimeError("x")

    d = decide([BadName()])
    assert d.outcome is OC.DENY and all("SECRET" not in r for r in d.reasons)


def test_a_hanging_async_stage_times_out_to_deny() -> None:
    async def hang(a: Action, c: GateContext) -> StageResult:
        await asyncio.Event().wait()
        raise AssertionError

    d = asyncio.run(Gate([hang], stage_timeout_s=0.01).decide(action(), ctx()))
    assert d.outcome is OC.DENY and d.reasons == ("stage:function:timeout",)


def test_generator_exit_from_a_stage_denies_and_task_group_cancellation_propagates() -> None:
    assert decide([Boom(GeneratorExit())]).outcome is OC.DENY
    assert decide([Boom(ExceptionGroup("g", [ValueError()]))]).outcome is OC.DENY
    with pytest.raises(BaseExceptionGroup):
        decide([Boom(BaseExceptionGroup("g", [asyncio.CancelledError()]))])


def test_a_coroutine_returning_a_coroutine_denies() -> None:
    async def inner() -> StageResult:
        return StageResult(OC.ALLOW)

    async def outer(a: Action, c: GateContext) -> Any:
        return inner()

    assert decide([outer]).outcome is OC.DENY


def test_allowed_live_is_only_live_allow() -> None:
    assert allowed_live(decide([Fixed(OC.ALLOW)]))
    assert not allowed_live(decide([Fixed(OC.ALLOW)], ctx(Mode.REHEARSAL)))
    assert not allowed_live(decide([Fixed(OC.CONFIRM_HEADS_UP, "x.h")]))


class Flipping(Stub):
    """focused() answers a secure field first, then an ordinary one."""

    def __init__(self) -> None:
        super().__init__()
        self.answers = [
            TargetInfo("AXSecureTextField", "Notes", secure=True),
            TargetInfo("AXTextField", "Notes"),
        ]

    def focused(self) -> TargetInfo | None:
        return self.answers.pop(0) if self.answers else None


def test_paste_reads_focus_once() -> None:
    c = GateContext(resolver=Flipping(), mode=Mode.LIVE, ui_language="en")
    assert run_stage(action(Verb.KEYS, None, args={"combo": "cmd+v"}), c).outcome is OC.CONFIRM_MUST


def test_multi_word_keyword_reasons_survive_the_reason_pattern() -> None:
    field = TargetInfo("AXTextField", "Enter the code we sent")
    # F187 (ADR 0055): credential entry is hard-deny's (deny.credential); the classifier's reason still
    # survives the reason pattern (hc.safety.intent.classify carries it)
    from hc.safety.intent import classify

    reasons = classify(action(Verb.PUT, args={"text": "1"}), ctx(e1=field).resolver).reasons
    assert any(r.startswith("keyword:credential:") for r in reasons)
    d = asyncio.run(
        Gate([HardDenyStage(hard_rules())]).decide(action(Verb.PUT, args={"text": "1"}), ctx(e1=field))
    )
    assert (d.outcome, d.rule_ids) == (OC.DENY, ("deny.credential",))
