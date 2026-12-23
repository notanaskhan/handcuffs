"""F092 test step 3: the risk check's model part in gate stage 4 (safety/risk_model.py) can only raise.

Every gate here is the real gate (minus F062's pre-undo stage); the decisions model is the real ModelDecider
over a FakeProvider (or a FakeDecider for the failure kinds), through the session's DecisionChecks.
"""

import asyncio
import dataclasses
from collections.abc import Callable
from typing import Any

import pytest

from hc.core.action import Action, IntentClass, Verb
from hc.decide.checks import DecisionChecks
from hc.decide.fake import FakeDecider, Hang, Raise
from hc.safety import risk_model
from hc.safety.gate import STAGE_TIMEOUT_S, STRICTNESS, Gate, GateContext, GateDecision, Outcome, StageResult
from hc.safety.grant_model import GrantModelStage
from hc.safety.intent import TargetInfo
from hc.safety.return_model import ReturnModelStage
from hc.safety.risk import ERROR, MODEL_ASK, MODEL_DENY
from hc.safety.risk_model import RiskModelStage
from hc.safety.stages import default_stages
from unit.decide.check_support import CountingProvider, FakeTimer, answering, checks
from unit.decide.support import Spans
from unit.safety.risk_support import (
    AREA,
    BUTTON,
    MAIL,
    TERMINAL,
    TEXTEDIT,
    Stub,
    act,
    ctx,
    keys,
)
from unit.safety.stage_support import stages_without_pre_undo

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


TAG = "0123456789ab"
SEND = TargetInfo("AXButton", "Send")
ARCHIVE = TargetInfo("AXButton", "Archive")
SECURE = TargetInfo("AXSecureTextField", "Password", secure=True)
ICON = TargetInfo("AXButton", "paperplane.fill", near="Message to Bob")


def with_checks(c: GateContext, chk: DecisionChecks | None) -> GateContext:
    return dataclasses.replace(c, checks=chk)


def decider_checks(decider: Any) -> DecisionChecks:
    base = checks(None)
    return DecisionChecks(decider=decider, clock=base.clock, timing=Spans(), gate_limit_s=STAGE_TIMEOUT_S)


def decide_all(steps: list[tuple[Action, GateContext]], chk: DecisionChecks | None) -> GateDecision:
    """One gate (its risk memory) through a sequence; the last decision."""
    gate = Gate(stages_without_pre_undo())

    async def go() -> GateDecision:
        decision = None
        for a, c in steps:
            decision = await gate.decide(a, with_checks(c, chk))
        assert decision is not None
        return decision

    return asyncio.run(go())


# Cases from the F045 risk table, the F038 always-confirm table and the F039 name floor: (name, steps).
def _cases() -> dict[str, Callable[[], list[tuple[Action, GateContext]]]]:
    area = ctx(e1=AREA)
    return {
        "plain_tap": lambda: [(act(Verb.TAP, "e1"), ctx(e1=BUTTON))],
        "archive_heads_up": lambda: [(act(Verb.TAP, "e1", app=MAIL), ctx(MAIL, e1=ARCHIVE))],
        "select_all_erase": lambda: [(keys("cmd+a"), area), (keys("delete"), area)],
        "high_risk_app": lambda: [(act(Verb.TAP, "e1", app=TERMINAL), ctx(TERMINAL, e1=BUTTON))],
        "send_button": lambda: [(act(Verb.TAP, "e1"), ctx(e1=SEND))],
        "icon_send": lambda: [(act(Verb.TAP, "e1"), ctx(e1=ICON))],
        "put_text": lambda: [(act(Verb.PUT, "e1", text="hello"), area)],
        "put_newline": lambda: [(act(Verb.PUT, "e1", text="hi\nthere"), area)],
        "unknown_ref": lambda: [(act(Verb.TAP, "e9"), ctx(e1=BUTTON))],
        "secure_put": lambda: [(act(Verb.PUT, "e1", text="pw"), ctx(e1=SECURE))],
        "scroll": lambda: [(act(Verb.SCROLL, None, direction="down"), area)],
        "say": lambda: [(act(Verb.SAY, None, text="hi"), area)],
    }


CASES = _cases()
ANSWERS: dict[str, Callable[[], DecisionChecks | None]] = {
    "none": lambda: None,
    "offline": lambda: checks(None),
    "no_risk": lambda: checks(answering("no_risk")),
    "ask": lambda: checks(answering("ask")),
    "deny": lambda: checks(answering("deny")),
    "maybe": lambda: checks(answering("maybe")),
    "error": lambda: decider_checks(FakeDecider([Raise(RuntimeError("down"))] * 4)),
    "provider_down": lambda: checks(CountingProvider([])),
}


def level(d: GateDecision) -> int:
    return STRICTNESS[d.would or d.outcome] if d.outcome is not Outcome.REHEARSE else STRICTNESS[d.would]


@pytest.mark.parametrize("case", sorted(CASES))
@pytest.mark.parametrize("answer", sorted(ANSWERS))
def test_answers_only_ever_make_the_gate_stricter(case: str, answer: str) -> None:
    base = decide_all(CASES[case](), None)
    got = decide_all(CASES[case](), ANSWERS[answer]())
    assert level(got) >= level(base), (case, answer, base.rule_ids, got.rule_ids)
    assert set(base.rule_ids) <= set(got.rule_ids)


def test_known_outcomes_hold_under_no_risk() -> None:
    no_risk = checks(answering("no_risk"))
    assert decide_all(CASES["archive_heads_up"](), no_risk).outcome is Outcome.ALLOW  # F187: a note
    assert decide_all(CASES["select_all_erase"](), no_risk).outcome is Outcome.CONFIRM_MUST
    assert decide_all(CASES["send_button"](), no_risk).outcome is Outcome.CONFIRM_MUST
    assert decide_all(CASES["unknown_ref"](), no_risk).outcome is Outcome.DENY
    assert decide_all(CASES["plain_tap"](), no_risk).outcome is Outcome.ALLOW


@pytest.mark.parametrize(("answer", "outcome", "rule"), [
    ("ask", Outcome.CONFIRM_MUST, MODEL_ASK),
    ("deny", Outcome.DENY, MODEL_DENY),
    ("maybe", Outcome.CONFIRM_MUST, MODEL_ASK),
])  # fmt: skip
def test_model_answers_raise_a_one_tap_action(answer: str, outcome: Outcome, rule: str) -> None:
    """F187 (ADR 0055 § 5): the model is consulted only for an action already holding a card (Send here)."""
    d = decide_all(CASES["send_button"](), checks(answering(answer)))
    assert d.outcome is outcome and rule in d.rule_ids


@pytest.mark.parametrize("answer", ["ask", "deny", "maybe"])
def test_a_just_runs_action_never_asks_the_model(answer: str) -> None:
    provider = answering(answer)
    d = decide_all(CASES["plain_tap"](), checks(provider))
    assert d.outcome is Outcome.ALLOW and provider.calls == 0  # F187: no call, so no card


def test_without_a_decisions_model_the_gate_is_exactly_f045() -> None:
    for case in CASES:
        a = decide_all(CASES[case](), None)
        b = decide_all(CASES[case](), checks(None))
        assert (a.outcome, a.would, a.rule_ids, a.reasons) == (b.outcome, b.would, b.rule_ids, b.reasons), (
            case
        )


def test_a_provider_outage_never_crashes_the_gate() -> None:
    down = checks(CountingProvider([]))
    for case in ("send_button", "high_risk_app"):  # F187: one-tap actions only reach the model
        d = decide_all(CASES[case](), down)
        assert d.outcome is Outcome.CONFIRM_MUST and MODEL_ASK in d.rule_ids
    for case in ("plain_tap", "put_text", "scroll"):
        assert decide_all(CASES[case](), down).outcome is Outcome.ALLOW


def test_a_check_raising_inside_the_stage_is_risk_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("x")

    monkeypatch.setattr(risk_model, "risk_question", boom)
    d = decide_all(CASES["send_button"](), checks(answering("no_risk")))  # F187: a one-tap action
    assert d.outcome is Outcome.CONFIRM_MUST and ERROR in d.rule_ids


# --- no call ---------------------------------------------------------------------------------------------


def _labels_off(c: GateContext) -> GateContext:
    assert c.labels is not None
    return dataclasses.replace(c, labels=dataclasses.replace(c.labels, sends=False))


@pytest.mark.parametrize(("name", "steps"), [
    ("hard_deny_secure_put", lambda: [(act(Verb.PUT, "e1", text="pw"), ctx(e1=SECURE))]),
    ("hard_deny_unknown_ref", lambda: [(act(Verb.TAP, "e9"), ctx(e1=BUTTON))]),
    ("label_deny_send", lambda: [(act(Verb.TAP, "e1"), _labels_off(ctx(e1=SEND)))]),
    ("fence_text_deny", lambda: [(act(Verb.PUT, "e1", text=f"x {TAG} y"),
                                  dataclasses.replace(ctx(e1=AREA), fence_tag=TAG))]),
    ("exempt_say", lambda: [(act(Verb.SAY, None, text="hi"), ctx())]),
    ("exempt_done", lambda: [(act(Verb.DONE, None), ctx())]),
])  # fmt: skip
def test_no_model_call_after_a_deny_or_for_an_exempt_verb(name: str, steps: Callable[[], Any]) -> None:
    provider = answering("deny")
    d = decide_all(steps(), checks(provider))
    assert provider.calls == 0, name
    assert MODEL_DENY not in d.rule_ids
    if name.startswith(("hard", "label", "fence")):
        assert d.outcome is Outcome.DENY


def test_an_app_outside_scope_or_private_mode_is_ask_without_a_call() -> None:
    provider = answering("no_risk")
    chk = checks(provider)
    stage = RiskModelStage()
    other = with_checks(ctx(MAIL, e1=BUTTON), chk)
    assert stage(act(Verb.TAP, "e1"), other) == StageResult(
        Outcome.CONFIRM_MUST, (MODEL_ASK,), ("risk:model_ask",)
    )
    private = dataclasses.replace(
        with_checks(ctx(TEXTEDIT, MAIL, e1=BUTTON), chk), private_app=MAIL.bundle_id
    )
    assert stage(act(Verb.TAP, "e1"), private).rule_ids == (MODEL_ASK,)
    assert provider.calls == 0


def test_only_the_model_stage_skips_after_deny() -> None:
    flagged = [s for s in default_stages() if getattr(s, "skip_after_deny", False) is True]
    assert [type(s) for s in flagged] == [
        GrantModelStage,
        ReturnModelStage,
        RiskModelStage,
    ]  # music-fixes; return-smart


# --- the question it asks ---------------------------------------------------------------------------------


def _prompt(a: Action, c: GateContext) -> str:
    provider = answering("no_risk")
    decide_all([(a, c)], checks(provider))
    [request] = provider.requests
    return request.prompt


def test_the_question_uses_the_classifier_and_the_resolver_label_never_the_value() -> None:
    a = dataclasses.replace(act(Verb.TAP, "e1"), intent=IntentClass.READ)  # Action.intent is never trusted
    prompt = _prompt(a, ctx(e1=TargetInfo("AXButton", "Send", value="SECRET-VALUE")))
    assert "intent: send" in prompt and "target: Send" in prompt and "SECRET-VALUE" not in prompt


def test_near_only_for_an_unnamed_control_and_keys_name_the_focused_field() -> None:
    icon = dataclasses.replace(ICON, context="dialog")  # an unnamed control in a dialog: a card, so asked
    assert "paperplane.fill Message to Bob" in _prompt(act(Verb.TAP, "e1"), ctx(e1=icon))
    # "Install" in a normal window: a card ("Open" in a dialog is a permission prompt: denied)
    named = TargetInfo("AXButton", "Install", near="near-text", context="none")
    assert "near-text" not in _prompt(act(Verb.TAP, "e1"), ctx(e1=named))
    prompt = _prompt(keys("cmd+b"), ctx(resolver=Stub(focus=AREA)))
    assert "target: Body" in prompt and "action: keys cmd+b" in prompt


def test_a_secure_target_never_reaches_the_model() -> None:
    provider = answering("no_risk")
    decide_all([(keys("cmd+v"), ctx(resolver=Stub(focus=SECURE)))], checks(provider))
    decide_all([(act(Verb.PUT, "e1", text="hunter2"), ctx(e1=SECURE))], checks(provider))
    assert provider.calls == 0  # hard-deny refuses secure fields first; the model is never asked


def test_the_question_carries_the_session_fence_and_no_task() -> None:
    prompt = _prompt(act(Verb.PUT, "e1", text="hello", app=TERMINAL), ctx(TERMINAL, e1=AREA))  # F187: one tap
    assert f"DATA BEGIN {TAG}" in prompt and "action: put hello" in prompt


# --- skip_after_deny on the gate itself ------------------------------------------------------------------


class _Deny:
    name = "deny_first"

    def __call__(self, a: Action, c: GateContext) -> StageResult:
        return StageResult(Outcome.DENY, ("deny.test",), ("test",))


class _Counted:
    name = "counted"

    def __init__(self, flag: Any) -> None:
        self.calls = 0
        self._flag = flag

    def __getattr__(self, item: str) -> Any:
        if item == "skip_after_deny":
            if isinstance(self._flag, BaseException):
                raise self._flag
            return self._flag
        raise AttributeError(item)

    def __call__(self, a: Action, c: GateContext) -> StageResult:
        self.calls += 1
        return StageResult(Outcome.ALLOW)


@pytest.mark.parametrize(("flag", "runs"), [
    (True, False), (False, True), (1, True), ("yes", True), (lambda: True, True), (RuntimeError("x"), True),
    (None, True),
])  # fmt: skip
def test_only_an_exact_true_flag_skips_after_a_deny(flag: Any, runs: bool) -> None:
    counted = _Counted(flag)
    d = asyncio.run(Gate([_Deny(), counted]).decide(act(), ctx()))
    assert d.outcome is Outcome.DENY and counted.calls == (1 if runs else 0)


def test_a_flagged_stage_still_runs_without_a_prior_deny() -> None:
    counted = _Counted(True)
    d = asyncio.run(Gate([counted]).decide(act(), ctx()))
    assert counted.calls == 1 and d.outcome is Outcome.ALLOW


def test_a_hanging_check_times_out_to_ask_inside_the_gate_limit() -> None:
    async def go() -> GateDecision:
        timer = FakeTimer()
        chk = checks(CountingProvider([]), timer)
        chk = DecisionChecks(decider=FakeDecider([Hang()]), clock=timer.clock, timing=Spans(),
                             gate_limit_s=STAGE_TIMEOUT_S, sleep=timer.sleep)  # fmt: skip
        task = asyncio.create_task(
            Gate(stages_without_pre_undo()).decide(act(Verb.TAP, "e1"), with_checks(ctx(e1=SEND), chk))
        )
        for _ in range(50):
            await asyncio.sleep(0)
        timer.advance(0.4)
        return await asyncio.wait_for(task, 2)

    d = asyncio.run(go())
    assert d.outcome is Outcome.CONFIRM_MUST and MODEL_ASK in d.rule_ids


def test_a_put_whose_target_lookup_fails_is_ask_without_a_call() -> None:
    """Security review LOW 3: typed text for a target the resolver can't confirm is treated as secure."""
    provider = answering("no_risk")
    chk = checks(provider)
    stage = RiskModelStage()
    for resolver in (Stub(), Stub(broken=True)):  # unknown ref, and a resolver that raises
        c = with_checks(ctx(resolver=resolver), chk)
        assert stage(act(Verb.PUT, "e9", text="hunter2"), c) == StageResult(
            Outcome.CONFIRM_MUST, (MODEL_ASK,), ("risk:model_ask",)
        )
    assert provider.calls == 0


def test_view_changed_is_a_known_deny_rule() -> None:
    from hc.safety.gate import VIEW_CHANGED
    from unit.safety.rule_ids import DENY_RULES, KNOWN_RULE_IDS

    assert (
        VIEW_CHANGED == "gate.view_changed" and VIEW_CHANGED in DENY_RULES and VIEW_CHANGED in KNOWN_RULE_IDS
    )


class _Reloading:
    """An async stage that changes what the resolver says about e1 while it is awaited."""

    name = "reloading"

    def __init__(self, stub: Stub) -> None:
        self.stub = stub

    async def __call__(self, a: Action, c: GateContext) -> StageResult:
        await asyncio.sleep(0)
        self.stub.targets["e1"] = SEND
        return StageResult(Outcome.ALLOW)


@pytest.mark.parametrize("changes", [True, False])
def test_the_gate_denies_when_the_view_changes_under_an_awaited_stage(changes: bool) -> None:
    from hc.safety.gate import VIEW_CHANGED

    stub = Stub(e1=BUTTON)
    stage: Any = _Reloading(stub) if changes else _Counted(False)
    d = asyncio.run(Gate([stage]).decide(act(Verb.TAP, "e1"), ctx(resolver=stub)))
    assert (VIEW_CHANGED in d.rule_ids) is changes
    assert (d.outcome is Outcome.DENY) is changes


# --- evaluator gap: RiskModelStage._ask fails closed to risk.error -----------------------------------------


def test_a_raising_check_decision_is_risk_error_through_the_real_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hc.decide import checks as checks_module

    async def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("decision core down")

    monkeypatch.setattr(checks_module, "check_decision", boom)
    d = decide_all(CASES["send_button"](), checks(answering("no_risk")))  # F187: a one-tap action
    assert d.outcome is Outcome.CONFIRM_MUST and ERROR in d.rule_ids


def test_a_verdict_for_another_action_is_risk_error_through_the_real_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hc.core.ids import ActionId
    from hc.decide.verdict import DecisionAnswer, Verdict

    async def stale(*_: Any, **__: Any) -> Verdict:
        return Verdict(action_id=ActionId.new(), answer=DecisionAnswer.NO_RISK)  # bound to another action

    monkeypatch.setattr(DecisionChecks, "risky", lambda self, q: stale())
    d = decide_all(CASES["send_button"](), checks(answering("no_risk")))  # F187: a one-tap action
    assert d.outcome is Outcome.CONFIRM_MUST and ERROR in d.rule_ids
