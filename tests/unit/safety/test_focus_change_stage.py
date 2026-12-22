"""F053 (contract Rev 1 § 1.1-1.2, Rev 3): a bring-forward is its own gate decision, a focus change.

The real `Gate(default_stages())` over the F045 fakes: the runtime-only verb `bring_forward` (intent
`focus_change`) is judged like any app-touching action; the per-agent toggle asks first; no verified
pid denies; no decisions-model call is ever made for it.
"""

import asyncio
import dataclasses

import pytest

from hc.core.action import Action, IntentClass, Verb
from hc.core.ids import ActionId
from hc.core.refs import AppRef
from hc.safety.focus_change import ASK_FIRST, UNVERIFIED, FocusChangeStage
from hc.safety.gate import Gate, GateContext, GateDecision, Mode, Outcome, StageResult
from hc.safety.intent import classify
from hc.safety.stages import default_stages
from unit.decide.check_support import answering, checks
from unit.safety.risk_support import MAIL, T1, TEXTEDIT, A, Stub, act, ctx


def focus(app: AppRef = TEXTEDIT) -> Action:
    return Action(id=ActionId.new(), agent=A, app=app, verb=Verb.BRING_FORWARD, turn=T1, line_no=1)


def decide(action: Action, c: GateContext) -> GateDecision:
    return asyncio.run(Gate(default_stages()).decide(action, c))


def toggled(c: GateContext, on: bool = True) -> GateContext:
    return dataclasses.replace(c, ask_before_bring_forward=on)


def test_the_verb_is_a_focus_change() -> None:
    assert Verb.BRING_FORWARD.value == "bring_forward"
    assert classify(focus(), Stub()).intent is IntentClass.FOCUS_CHANGE


def test_toggle_off_allows() -> None:
    d = decide(focus(), ctx())
    assert d.outcome is Outcome.ALLOW and d.rule_ids == ()


def test_toggle_on_confirm_must() -> None:
    d = decide(focus(), toggled(ctx()))
    assert d.outcome is Outcome.CONFIRM_MUST and d.rule_ids == (ASK_FIRST,)
    assert ASK_FIRST == "focus_change.ask_first"


def test_rehearsal_says_what_live_would_do() -> None:
    off = decide(focus(), ctx(mode=Mode.REHEARSAL))
    on = decide(focus(), toggled(ctx(mode=Mode.REHEARSAL)))
    assert (off.outcome, off.would) == (Outcome.REHEARSE, Outcome.ALLOW)
    assert (on.outcome, on.would) == (Outcome.REHEARSE, Outcome.CONFIRM_MUST)


def test_unverified_pid_denied() -> None:
    unverified = dataclasses.replace(TEXTEDIT, pid=None)
    d = decide(focus(unverified), ctx(unverified))
    assert d.outcome is Outcome.DENY and UNVERIFIED in d.rule_ids
    assert UNVERIFIED == "focus_change.unverified"


def test_the_stage_ignores_every_other_verb() -> None:
    stage = FocusChangeStage()
    for verb, target in ((Verb.TAP, "e1"), (Verb.KEYS, None), (Verb.LOOK, None)):
        assert stage(act(verb, target, combo="cmd+a") if verb is Verb.KEYS else act(verb, target),
                     toggled(ctx())) == StageResult(Outcome.ALLOW)  # fmt: skip


def test_reads_off_denies() -> None:
    c = ctx()
    assert c.labels is not None
    d = decide(focus(), dataclasses.replace(c, labels=dataclasses.replace(c.labels, reads=False)))
    assert d.outcome is Outcome.DENY and "label.reads" in d.rule_ids


def test_another_app_is_out_of_scope() -> None:
    d = decide(focus(MAIL), ctx())
    assert d.outcome is Outcome.DENY


def test_private_mode_for_another_app_denies() -> None:
    d = decide(focus(), dataclasses.replace(ctx(TEXTEDIT, MAIL), private_app=MAIL.bundle_id))
    assert d.outcome is Outcome.DENY


def test_the_toggle_never_loosens_a_deny() -> None:
    d = decide(focus(MAIL), toggled(ctx()))
    assert d.outcome is Outcome.DENY


def test_focus_decision_makes_no_model_call() -> None:
    provider = answering("deny")
    d = decide(focus(), dataclasses.replace(ctx(), checks=checks(provider)))
    assert provider.calls == 0 and d.outcome is Outcome.ALLOW


@pytest.mark.parametrize("value", [1, "yes", None])
def test_the_toggle_must_be_an_exact_bool(value: object) -> None:
    with pytest.raises(TypeError):
        dataclasses.replace(ctx(), ask_before_bring_forward=value)


def launch(app: AppRef = TEXTEDIT) -> Action:
    return Action(id=ActionId.new(), agent=A, app=dataclasses.replace(app, pid=None), verb=Verb.LAUNCH,
                  turn=T1, line_no=1, args={"bundle_id": app.bundle_id})  # fmt: skip


def test_a_launch_brings_the_app_forward_so_the_toggle_asks_first_too() -> None:
    """music-fixes (human 2026-12-22): "open X" now shows X in front (the client opens it activating), so
    the agent's "ask before bringing apps forward" toggle covers a launch as well; off, the stage allows."""
    stage = FocusChangeStage()
    on = stage(launch(), toggled(ctx()))
    assert on.outcome is Outcome.CONFIRM_MUST and on.rule_ids == (ASK_FIRST,)
    assert stage(launch(), ctx()).outcome is Outcome.ALLOW


def test_a_launch_with_no_pid_is_not_denied_as_unverified() -> None:
    """A launch's app usually isn't running yet: no pid is normal there, unlike a bring-forward."""
    assert FocusChangeStage()(launch(), ctx()).outcome is Outcome.ALLOW
