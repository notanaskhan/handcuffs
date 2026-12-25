"""v1.25 live map: the ticket body of a map action is built only from what the gate judged (hc.safety.cu_body
over hc.cu.map_view): the element, its version and facts, the expected effect and the typed text or key."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from hc.core.refs import AppRef
from hc.cu.map_view import build
from hc.safety.cu_body import CuStep, input_body
from hc.wire.map import MapElement
from unit.safety.ticket_support import AGENT, TURN

APP = AppRef(bundle_id="com.google.Chrome", pid=4242, name="Chrome")
ELEMENT = MapElement(id=7, role="AXTextField", label="Search", inferred=False, x=0, y=0, w=10, h=10,
                     enabled=True, focused=False, selected=None, press=False, sensitive=False,
                     window=0, group=None)  # fmt: skip


def made(kind: str = "type", text: str | None = "Dubai", expected: str = "text") -> tuple[Any, Any]:
    return build(kind, ELEMENT, version=4, expected=expected, text=text, agent=AGENT, app=APP,
                 turn=TURN, line_no=1, shot_id=None, site="example.test")  # fmt: skip


def body(action: Any, view: Any) -> dict[str, Any] | None:
    decision = SimpleNamespace(action_id=action.id, decision_id="dec_test")
    return input_body(decision, action, SimpleNamespace(resolver=view))


def test_the_body_carries_exactly_the_judged_element_and_text() -> None:
    action, view = made()
    got = body(action, view)
    assert got is not None and got["member"] == "map_act"
    assert got["args"]["map"] == {
        "map_version": 4,
        "element_id": 7,
        "kind": "type",
        "expected": "text",
        "judged": {"role": "AXTextField", "label": "Search", "sensitive": False},
    }
    assert got["args"]["text"] == "Dubai" and got["args"]["point"] is None
    assert got["app"] == {"bundle_id": "com.google.Chrome", "pid": 4242}
    assert view.policy_facts()["member"] == "map.type" and view.resolve("e1").label == "Search"


def test_a_step_that_differs_from_the_judged_action_has_no_body() -> None:
    action, view = made()
    for change in ({"text": "Paris"}, {"map": {**view.cu_step.args["map"], "element_id": 8}},
                   {"map": {**view.cu_step.args["map"], "judged": {"role": "AXButton", "label": "Send",
                                                               "sensitive": False}}},
                   {"point": {"x": 1, "y": 2}}):  # fmt: skip
        step = CuStep(shot_id=view.cu_step.shot_id, member="map_act", args={**view.cu_step.args, **change})
        assert body(action, replace(view, cu_step=step)) is None, change
    other = replace(action, args={**action.args, "label": "Send"})
    assert body(other, view) is None


def test_a_key_binds_its_combo_and_a_click_carries_no_text() -> None:
    action, view = made("key", "return", "search")
    got = body(action, view)
    assert got is not None and got["args"]["text"] == "return" and action.args["combo"] == "return"
    click, cview = made("click", None, "page")
    got = body(click, cview)
    assert got is not None and got["args"]["text"] is None and got["args"]["map"]["kind"] == "click"
