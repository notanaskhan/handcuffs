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
ELEMENT = MapElement(id=7, role="AXTextField", subrole=None, label="Search", near=None, inferred=False, x=0,
                     y=0, w=10,
                     h=10, enabled=True, focused=False, selected=None, press=False, sensitive=False,
                     window=0, group=None, keys=None, menu=False, in_frame=False)  # fmt: skip


def made(kind: str = "type", text: str | None = "Dubai", expected: str = "text",
         element: MapElement = ELEMENT) -> tuple[Any, Any]:  # fmt: skip
    return build(kind, element, version=4, expected=expected, text=text, agent=AGENT, app=APP,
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
        "judged": {
            "role": "AXTextField",
            "label": "Search",
            "near": None,
            "inferred": False,
            "sensitive": False,
        },
        "drop": None,
    }
    assert got["args"]["text"] == "Dubai" and got["args"]["point"] is None
    assert got["app"] == {"bundle_id": "com.google.Chrome", "pid": 4242}
    assert view.policy_facts()["member"] == "map.type" and view.resolve("e1").label == "Search"


def test_a_step_that_differs_from_the_judged_action_has_no_body() -> None:
    action, view = made()
    for change in ({"text": "Paris"}, {"map": {**view.cu_step.args["map"], "element_id": 8}},
                   {"map": {**view.cu_step.args["map"], "judged": {"role": "AXButton", "label": "Send",
                                                               "near": None, "inferred": False,
                                                               "sensitive": False}}},
                   {"map": {**view.cu_step.args["map"], "judged": {**view.cu_step.args["map"]["judged"],
                                                               "near": "Order total $499"}}},
                   {"map": {**view.cu_step.args["map"], "judged": {**view.cu_step.args["map"]["judged"],
                                                               "inferred": True}}},
                   {"point": {"x": 1, "y": 2}}):  # fmt: skip
        step = CuStep(shot_id=view.cu_step.shot_id, member="map_act", args={**view.cu_step.args, **change})
        assert body(action, replace(view, cu_step=step)) is None, change
    for change in ({"label": "Send"}, {"near": "Order total $499"}, {"inferred": 1}):
        assert body(replace(action, args={**action.args, **change}), view) is None, change


def test_near_and_inferred_are_bound_in_the_digest_and_the_body() -> None:
    priced = MapElement(**{**ELEMENT.model_dump(), "role": "AXButton", "label": "Confirm",
                           "near": "Order total $49.99"})  # fmt: skip
    action, view = build("click", priced, version=4, expected="page", text=None, agent=AGENT, app=APP,
                         turn=TURN, line_no=1, shot_id=None, site=None)  # fmt: skip
    assert action.args["near"] == "Order total $49.99" and action.args["inferred"] == 0
    got = body(action, view)
    assert got is not None and got["args"]["map"]["judged"]["near"] == "Order total $49.99"


def test_a_key_binds_its_combo_and_a_click_carries_no_text() -> None:
    action, view = made("key", "return", "search")
    got = body(action, view)
    assert got is not None and got["args"]["text"] == "return" and action.args["combo"] == "return"
    click, cview = made("click", None, "page")
    got = body(click, cview)
    assert got is not None and got["args"]["text"] is None and got["args"]["map"]["kind"] == "click"


def test_v128_choose_is_a_pick_of_the_value_and_set_a_press_of_on_or_off() -> None:
    from hc.core.action import Verb

    popup = MapElement(**{**ELEMENT.model_dump(), "role": "AXPopUpButton", "label": "Cabin"})
    action, view = made("choose", "Business", "control", popup)
    got = body(action, view)
    assert action.verb is Verb.PICK and action.args["item"] == "Business"
    assert got is not None and got["args"]["text"] == "Business" and got["args"]["map"]["kind"] == "choose"
    assert view.policy_facts()["member"] == "map.choose"
    action, view = made("set", "on", "control")
    got = body(action, view)
    assert action.verb is Verb.TAP and action.args["state"] == "on"
    assert got is not None and got["args"]["text"] == "on"
    for kind, text, other in (("choose", "Business", "First"), ("set", "on", "off")):
        action, view = made(kind, text, "control", popup)
        args = {**view.cu_step.args, "text": other}
        step = CuStep(shot_id=view.cu_step.shot_id, member="map_act", args=args)
        assert body(action, replace(view, cu_step=step)) is None  # a value the gate didn't judge: no body


def test_v128_choosing_into_a_field_is_judged_as_typing() -> None:
    from hc.core.action import Verb

    action, view = made("choose", "Dubai", "control")  # ELEMENT is a text field
    got = body(action, view)
    assert action.verb is Verb.PUT and action.args["text"] == "Dubai" and "item" not in action.args
    assert view.policy_facts()["member"] == "map.type" and view.focus is not None
    assert got is not None and got["args"]["map"]["kind"] == "choose" and got["args"]["text"] == "Dubai"


def test_a_toggle_buttons_subrole_reaches_the_gate() -> None:
    """Seam review M(c), v1.31: an aria-pressed button maps as AXCheckBox / AXToggle; the gate reads it as a
    button (never an entry control, never a consent box)."""
    from hc.cu.map_view import target_info
    from hc.safety.entry import entry_control
    from hc.safety.grant import consent_box

    toggle = MapElement(**{**ELEMENT.model_dump(), "role": "AXCheckBox", "subrole": "AXToggle",
                           "label": "I agree to the terms", "press": True})  # fmt: skip
    info = target_info(toggle)
    assert info.subrole == "AXToggle" and not entry_control(info)
    assert not consent_box(info, APP)
    box = MapElement(**{**toggle.model_dump(), "subrole": None})
    assert entry_control(target_info(box)) and consent_box(target_info(box), APP)


def test_v132_append_is_typing_at_the_end_and_binds_its_text() -> None:
    from hc.core.action import Verb

    action, view = made("append", " more")
    assert action.verb is Verb.PUT and action.args["at"] == "end" and action.args["text"] == " more"
    got = body(action, view)
    assert got is not None and got["args"]["map"]["kind"] == "append" and got["args"]["text"] == " more"
    assert view.policy_facts()["member"] == "map.append" and view.focus is not None
    step = CuStep(shot_id=view.cu_step.shot_id, member="map_act", args={**view.cu_step.args, "text": "other"})
    assert body(action, replace(view, cu_step=step)) is None
