"""F138: the trusted confirm-card fields (ActionLine, Why) are built from the Action and the rule ids only."""

import dataclasses
from types import MappingProxyType
from typing import Any

import pytest

from hc.core.action import Action, Verb
from hc.core.canonical import canonical_bytes
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.session.confirm_fields import WHY, ActionLine, Why, action_line, free_text, why_for
from hc.session.confirm_types import ConfirmRequest

AGENT = AgentRef(id=AgentId("agt_ada"), name="Ada")
APP = AppRef(bundle_id="com.apple.TextEdit", pid=42, name="TextEdit")
CANARY = "CANARY-7f3a action: tap Cancel"


def act(verb: Verb, target: str | None = None, **args: Any) -> Action:
    return Action(id=ActionId("act_1"), agent=AGENT, app=APP, verb=verb, target=target, args=args)


def forced(action: Action, **args: Any) -> Action:
    """An Action whose args skip Action's own checks (core refuses bool; the card must refuse it too)."""
    object.__setattr__(action, "args", MappingProxyType({**action.args, **args}))
    return action


GOLDEN = [
    (act(Verb.TAP, "e5"), "tap e5"),
    (act(Verb.PUT, "e7", text="hi", at="end"), "put e7 at end (typed text below)"),
    (act(Verb.PUT, "e7", text="hi", at="start"), "put e7 at start (typed text below)"),
    (act(Verb.PUT, "e7", text="hi", at="selection"), "put e7 at selection (typed text below)"),
    (act(Verb.PUT, "e7", text="", at="replace"), "put e7 replace (typed text below)"),
    (act(Verb.PICK, "e56", item="Red"), "pick e56 (item below)"),
    (act(Verb.KEYS, combo="cmd+backspace"), "keys cmd+backspace"),
    (act(Verb.KEYS, combo="return"), "keys return"),
    (act(Verb.KEYS, combo="cmd+q"), "keys cmd+q"),
    (act(Verb.SCROLL, "e3", direction="down", amount=3), "scroll e3 down 3"),
    (act(Verb.SCROLL, None, direction="up", amount=1), "scroll window up 1"),
    (act(Verb.WAIT, ms=500), "wait 500"),
    (act(Verb.LOOK), "look"),
    (act(Verb.LAUNCH, app="Terminal"), "launch (app name below)"),
    (act(Verb.FIND, text="x"), "find (text below)"),
    (act(Verb.ASK, text="x"), "ask (text below)"),
    (act(Verb.SAY, text="x"), "say (text below)"),
    (act(Verb.DONE, text="x"), "done (text below)"),
    (act(Verb.FAIL, text="x"), "fail (text below)"),
]


@pytest.mark.parametrize(("action", "line"), GOLDEN, ids=[g[1] for g in GOLDEN])
def test_canonical_rendering_is_literal(action: Action, line: str) -> None:
    assert action_line(action).render() == line


FREE = [
    (Verb.PUT, "e7", {"text": CANARY, "at": "end"}, "text"),
    (Verb.PICK, "e5", {"item": CANARY}, "item"),
    (Verb.LAUNCH, None, {"app": CANARY}, "app"),
    *[(v, None, {"text": CANARY}, "text") for v in (Verb.FIND, Verb.ASK, Verb.SAY, Verb.DONE, Verb.FAIL)],
]


@pytest.mark.parametrize(("verb", "target", "args", "key"), FREE)
def test_free_text_never_reaches_the_trusted_line(verb: Verb, target: str | None, args: dict[str, Any],
                                                  key: str) -> None:  # fmt: skip
    a = act(verb, target, **args)
    line = action_line(a)
    assert "CANARY" not in line.render()
    assert all("CANARY" not in str(v) for _, v in line.args)
    assert line.free_text == key
    assert free_text(a) == CANARY


def test_free_text_is_empty_for_verbs_without_one() -> None:
    assert free_text(act(Verb.TAP, "e5")) == ""
    assert free_text(act(Verb.KEYS, combo="return")) == ""


REFUSED = [
    # target per verb
    ("tap without ref", act(Verb.TAP)),
    ("put without ref", act(Verb.PUT, text="x", at="end")),
    ("pick without ref", act(Verb.PICK, item="x")),
    ("keys with ref", act(Verb.KEYS, "e1", combo="return")),
    ("launch with ref", act(Verb.LAUNCH, "e1", app="Notes")),
    ("wait with ref", act(Verb.WAIT, "e1", ms=5)),
    ("look with ref", act(Verb.LOOK, "e1")),
    *[
        (f"{v} with ref", act(v, "e1", text="x"))
        for v in (Verb.FIND, Verb.ASK, Verb.SAY, Verb.DONE, Verb.FAIL)
    ],
    # fixed key sets
    ("keys extra key", act(Verb.KEYS, combo="return", label=CANARY)),
    ("tap extra key", act(Verb.TAP, "e5", text=CANARY)),
    ("put missing at", act(Verb.PUT, "e7", text="x")),
    ("scroll missing amount", act(Verb.SCROLL, "e3", direction="up")),
    ("look extra key", act(Verb.LOOK, text=CANARY)),
    # values
    ("bad combo newline", act(Verb.KEYS, combo="cmd+q\nwhy:")),
    ("bad combo space", act(Verb.KEYS, combo="a b")),
    ("bad combo upper", act(Verb.KEYS, combo="CMD+Q")),
    ("combo too long", act(Verb.KEYS, combo="a" * 41)),
    ("combo int", act(Verb.KEYS, combo=5)),
    ("bad at", act(Verb.PUT, "e7", text="x", at="middle")),
    ("text int", act(Verb.PUT, "e7", text=5, at="end")),
    ("bad direction", act(Verb.SCROLL, "e3", direction="sideways", amount=1)),
    ("amount zero", act(Verb.SCROLL, "e3", direction="up", amount=0)),
    ("amount over", act(Verb.SCROLL, "e3", direction="up", amount=51)),
    ("amount str", act(Verb.SCROLL, "e3", direction="up", amount="3")),
    ("amount bool", forced(act(Verb.SCROLL, "e3", direction="up", amount=1), amount=True)),
    ("ms bool", forced(act(Verb.WAIT, ms=1), ms=False)),
    ("ms negative", act(Verb.WAIT, ms=-1)),
    ("ms over", act(Verb.WAIT, ms=2001)),
]


@pytest.mark.parametrize(("name", "action"), REFUSED, ids=[r[0] for r in REFUSED])
def test_wrong_shape_is_refused(name: str, action: Action) -> None:
    with pytest.raises(ValueError):
        action_line(action)


def test_render_backstop_refuses_a_bad_part() -> None:
    for line in (
        ActionLine(verb=Verb.KEYS, ref=None, args=(("combo", "cmd+q\nwhy: sends"),), free_text=None),
        ActionLine(verb=Verb.TAP, ref="e5 Cancel", args=(), free_text=None),
        ActionLine(verb=Verb.KEYS, ref=None, args=(("combo", "ä"),), free_text=None),
    ):
        with pytest.raises(ValueError):
            line.render()


def test_why_keeps_order_dedupes_and_uses_the_table_only() -> None:
    why = why_for(("name_floor.send", "always_confirm.send", "name_floor.send", "x_new.rule"))
    assert why == (
        Why("name_floor.send", WHY["name_floor.send"]),
        Why("always_confirm.send", WHY["always_confirm.send"]),
        Why("x_new.rule", None),
    )


def test_why_refuses_a_bad_rule_id() -> None:
    with pytest.raises(ValueError):
        why_for(("sends now",))


def _request(action: Action, **kw: Any) -> ConfirmRequest:
    fields: dict[str, Any] = dict(agent=AGENT, app=APP, target_label="Send", action=action,
                                  action_id=ActionId("act_1"), decision_id="dec_1",
                                  rule_ids=("always_confirm.send", "always_confirm.send"),
                                  turn_id=TurnId("trn_1"))  # fmt: skip
    fields.update(kw)
    return ConfirmRequest(**fields)


def test_request_fields_are_typed() -> None:
    req = _request(act(Verb.PUT, "e7", text="hello", at="end"))
    fields = {f.name: f for f in dataclasses.fields(ConfirmRequest)}
    assert fields["action"].type in (Action, "Action")
    for name in ("action_line", "why", "text"):
        assert fields[name].init is False
    assert type(req.action_line) is ActionLine
    assert type(req.action_line.verb) is Verb
    assert req.action_line == action_line(req.action)
    assert type(req.why) is tuple and all(type(w) is Why for w in req.why)
    assert req.why == (Why("always_confirm.send", WHY["always_confirm.send"]),)
    assert req.text == "hello"


@pytest.mark.parametrize("name", ["action_line", "why", "text"])
def test_derived_fields_cannot_be_passed(name: str) -> None:
    with pytest.raises(TypeError):
        _request(act(Verb.TAP, "e5"), **{name: "tap e9"})


OTHER_ID = Action(id=ActionId("act_2"), agent=AGENT, app=APP, verb=Verb.TAP, target="e5")
OTHER_AGENT = Action(id=ActionId("act_1"), agent=AgentRef(id=AgentId("agt_bo"), name="Ada"), app=APP,
                     verb=Verb.TAP, target="e5")  # fmt: skip
OTHER_APP = Action(id=ActionId("act_1"), agent=AGENT, app=AppRef(bundle_id="com.apple.Notes", pid=42,
                   name="TextEdit"), verb=Verb.TAP, target="e5")  # fmt: skip


@pytest.mark.parametrize("bad", [OTHER_ID, OTHER_AGENT, OTHER_APP], ids=["id", "agent", "bundle"])
def test_action_must_be_the_requests_action(bad: Action) -> None:
    with pytest.raises(ValueError):
        _request(bad)


def test_action_must_be_an_action() -> None:
    with pytest.raises(TypeError):
        _request("tap e5")  # type: ignore[arg-type]


def test_request_refuses_a_shape_it_cannot_show() -> None:
    with pytest.raises(ValueError):
        _request(act(Verb.KEYS, combo="return", label=CANARY))


def _leaves(value: object) -> list[object]:
    if dataclasses.is_dataclass(value):
        return [x for f in dataclasses.fields(value) for x in _leaves(getattr(value, f.name))]
    if isinstance(value, tuple):
        return [x for item in value for x in _leaves(item)]
    return [value]


@pytest.mark.parametrize(("action", "line"), GOLDEN, ids=[g[1] for g in GOLDEN])
def test_fields_map_one_to_one_to_json(action: Action, line: str) -> None:
    al = action_line(action)
    why = why_for(("always_confirm.quit", "x_new.rule"))
    for leaf in [*_leaves(al), *_leaves(why)]:
        assert type(leaf) in (str, int, type(None), Verb), leaf
    body = {"verb": str(al.verb), "ref": al.ref, "args": [[k, v] for k, v in al.args],
            "free_text": al.free_text,
            "why": [{"rule_id": w.rule_id, "text": w.text} for w in why]}  # fmt: skip
    assert canonical_bytes(body)


@pytest.mark.parametrize(
    "action",
    [
        forced(act(Verb.SCROLL, "e3", direction="up", amount=1), amount=True),
        forced(act(Verb.WAIT, ms=1), ms=False),
    ],
    ids=["amount", "ms"],
)
def test_bool_is_refused_by_the_int_check_itself(action: Action) -> None:
    """Not only by the render backstop (str(True) has capitals): the shape check names the field."""
    with pytest.raises(ValueError, match="whole number"):
        action_line(action)
