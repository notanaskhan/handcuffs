"""F092: the one helper reads the Action (ids, app, verb, the caller's intent, the resolver's label)."""

import pytest

from hc.core.action import IntentClass, Verb
from hc.decide.from_action import (
    REMAINING_MAX,
    SECURE,
    TYPED_MAX,
    Readback,
    ScreenChange,
    TargetText,
    Verify,
    action_facts,
    risk_question,
    stale_question,
    step_question,
)
from hc.decide.question import TEMPLATE_RISK, DecisionQuestion
from unit.decide.check_support import AGENT, APP, TURN, act


def test_facts_keep_ids_app_verb_intent_and_the_label() -> None:
    a = act(Verb.TAP, "e4")
    f = action_facts(a, intent=IntentClass.NAVIGATE, target=TargetText("Open", near="toolbar"))
    assert (f.action_id, f.agent, f.turn, f.app, f.verb) == (a.id, AGENT.id, TURN, APP, Verb.TAP)
    assert f.intent is IntentClass.NAVIGATE and f.target == "Open toolbar" and f.summary == "tap"


@pytest.mark.parametrize(("verb", "args", "summary"), [
    (Verb.PUT, {"text": "hello world"}, "put hello world"),
    (Verb.KEYS, {"combo": "cmd+s"}, "keys cmd+s"),
    (Verb.PICK, {"item": "Bold"}, "pick Bold"),
    (Verb.LAUNCH, {"app": "Notes"}, "launch Notes"),
    (Verb.SCROLL, {"direction": "down"}, "scroll down"),
    (Verb.LOOK, {}, "look"),
])  # fmt: skip
def test_summary_per_verb(verb: Verb, args: dict[str, str], summary: str) -> None:
    target = "e1" if verb in (Verb.PUT, Verb.PICK) else None
    f = action_facts(act(verb, target, **args), intent=None, target=TargetText())
    assert f.summary == summary


def test_typed_text_is_capped_and_hidden_for_a_secure_target() -> None:
    long = act(Verb.PUT, "e1", text="x" * 500)
    assert action_facts(long, intent=None, target=TargetText()).summary == "put " + "x" * TYPED_MAX
    secret = act(Verb.PUT, "e1", text="hunter2")
    f = action_facts(secret, intent=IntentClass.CREDENTIAL, target=TargetText("Password", secure=True))
    assert f.summary == f"put {SECURE}" and "hunter2" not in repr(f)


def test_never_trusts_action_intent_or_takes_another_type() -> None:
    with pytest.raises(TypeError):
        action_facts(act(), intent="send", target=TargetText())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        action_facts(act(), intent=None, target="Open")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        action_facts(object(), intent=None, target=TargetText())  # type: ignore[arg-type]


def test_target_text_never_holds_a_value() -> None:
    assert not hasattr(TargetText(), "value")


def test_risk_question_is_a_risk_v1_decision_question() -> None:
    a = act(Verb.TAP, "e2")
    q = risk_question(a, intent=IntentClass.SEND, target=TargetText("Send"))
    assert type(q) is DecisionQuestion and q.template == TEMPLATE_RISK
    assert (q.action_id, q.target, q.summary, q.intent) == (a.id, "Send", "tap", IntentClass.SEND)


def test_step_question_hides_readback_for_a_secure_target_and_keeps_expected_text() -> None:
    a = act(Verb.PUT, "e1", text="hunter2")
    q = step_question(a, intent=None, target=TargetText("Password", secure=True), verify=Verify.UNVERIFIABLE,
                      before=Readback(value=""), after=Readback(value="hunter2"))  # fmt: skip
    assert q.after.value == SECURE and q.expected is None and "hunter2" not in repr(q)
    plain = step_question(act(Verb.PUT, "e1", text="hi"), intent=None, target=TargetText("Title"),
                          verify=Verify.UNVERIFIABLE, before=Readback(),
                          after=Readback(value="hi"))  # fmt: skip
    assert plain.expected == "hi" and plain.bound_to == str(plain.action_id)


def test_readback_is_capped_and_typed() -> None:
    assert Readback(value="v" * 500).value == "v" * 120
    with pytest.raises(TypeError):
        Readback(children=-1)
    with pytest.raises(TypeError):
        Readback(selected="yes")  # type: ignore[arg-type]


def test_stale_question_keeps_at_most_three_next_first() -> None:
    rows = [
        (act(Verb.TAP, f"e{i}"), None, TargetText(f"was {i}"), TargetText(f"now {i}")) for i in range(1, 6)
    ]
    q = stale_question(rows, change=ScreenChange(rows_changed=1))
    assert len(q.remaining) == REMAINING_MAX and q.action_id == rows[0][0].id
    assert [r.now for r in q.remaining] == ["now 1", "now 2", "now 3"]
    with pytest.raises(ValueError):
        stale_question([], change=ScreenChange())
    with pytest.raises(TypeError):
        ScreenChange(rows_added=-1)
