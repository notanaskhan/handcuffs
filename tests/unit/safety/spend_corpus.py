"""F188 Rev 2 item 4: the pre-F188 Spends-off label corpus. A deterministic case builder; the denies it
produced on the contract commit (3825f765, before any F188 source change) are recorded in
`spends_off_corpus.json`. Spends-off denies may only get wider (fail closed), never narrower."""

import itertools
from collections.abc import Iterator

from hc.core.action import Action, Verb
from hc.safety.gate import GateContext, StageResult
from hc.safety.intent import TargetInfo
from hc.safety.label_stage import LabelStage
from unit.safety.smooth_support import View, act, all_on, button, context

LABELS = ("Continue", "Buy", "Kaufen", "Kaufen 4,99 €", "$4.99", "499", "1,299", "50%", "Envoyer", "Weiter",
          "Send", "Pay", "Open", "Get Info", "Commander", "注文", "Купить", "Book now", "Sort order", None,
          "Button", "Rent")  # fmt: skip
VALUES = (None, "$4.99", "100%", "120", "Buy", "Open")
NEARS = (None, "Total $4.99", "Order now", "Next step")
VERBS = ("tap", "pick", "space", "return", "put")
UIS = ("en", "de")


def _case(label: str | None, value: str | None, near: str | None, verb: str) -> tuple[Action, View]:
    control = button(label, value=value, near=near)
    if verb == "tap":
        return act(Verb.TAP), View(e1=control)
    if verb == "pick":
        popup = button("Actions", role="AXPopUpButton", value=value, near=near)
        return act(Verb.PICK, item=label or "Item"), View(e1=popup)
    if verb == "put":
        return act(Verb.PUT, text=" "), View(e1=control)
    return act(Verb.KEYS, None, combo=verb), View(control)


def cases() -> Iterator[tuple[str, Action, View, str]]:
    for (li, label), (vi, value), (ni, near), verb, ui in itertools.product(
        enumerate(LABELS), enumerate(VALUES), enumerate(NEARS), VERBS, UIS
    ):
        action, view = _case(label, value, near, verb)
        yield f"l{li}-v{vi}-n{ni}-{verb}-{ui}", action, view, ui


def spends_off(action: Action, view: View, ui: str) -> StageResult:
    ctx: GateContext = context(view, ui=ui, labels=all_on(spends=False))
    return LabelStage()(action, ctx)


def target(view: View) -> TargetInfo | None:
    return view.targets.get("e1") or view.focus
