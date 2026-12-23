"""Human 2026-12-23: a Return on a focused link is a click on it; security pass HIGH: only a web link in a
plain window with no default button (a native default button takes Return even with a link focused)."""

import pytest

from hc.core.action import Action, Verb
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.intent import IntentClass, TargetInfo, classify


class _Focus:
    def __init__(self, focused: TargetInfo | None) -> None:
        self._f = focused

    def focused(self) -> TargetInfo | None:
        return self._f

    def resolve(self, ref: str) -> TargetInfo | None:
        return None


def _keys(focused: TargetInfo | None) -> tuple[IntentClass, tuple[str, ...]]:
    action = Action(id=ActionId.new(), agent=AgentRef(id=AgentId("agt_cli"), name="cli"),
                    app=AppRef(bundle_id="com.google.Chrome", pid=1, name="Chrome"), verb=Verb.KEYS,
                    target=None, args={"combo": "return"}, turn=TurnId("trn_r"), line_no=1)  # fmt: skip
    c = classify(action, _Focus(focused))
    return c.intent, c.reasons


def _link(**kw: object) -> TargetInfo:
    base = {"role": "AXLink", "label": "Learn more", "in_web": True, "window_default_button": False,
            "context": "none", "secure": False}  # fmt: skip
    base.update(kw)
    return TargetInfo(**base)  # type: ignore[arg-type]


def test_return_on_a_plain_web_link_is_a_click() -> None:
    intent, reasons = _keys(_link())
    assert intent is not IntentClass.SEND and "keys:return-press" in reasons


@pytest.mark.parametrize("kw", [{"window_default_button": True}, {"window_default_button": None},
                                {"context": "sheet"}, {"in_web": False}, {"in_web": None}])  # fmt: skip
def test_a_default_button_or_unknown_window_keeps_the_send_rule(kw: dict[str, object]) -> None:
    intent, reasons = _keys(_link(**kw))
    assert intent is IntentClass.SEND and "keys:return-press" not in reasons


def test_a_send_link_still_sends() -> None:
    intent, _ = _keys(_link(label="Send message"))
    assert intent is IntentClass.SEND
