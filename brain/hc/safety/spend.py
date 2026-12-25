"""Money presses are one spend tap (F188, spec S-4, ADR 0055 § 3). Single purpose: read the money on a control
that an action would press.

- `press_fields` / `money_press`: the label stage's reading (hc.safety.label_stage `_press`): label, picked
  item, near text (named or not) and value, through label_words.money (the wide reading).
- `spend_press`: the always-confirm reading. The label, the picked item and near text on an unnamed control
  (its only name) get the wide reading; the value and near text on a named control only strong signals
  (label_words.strong_money: a currency symbol, a code or currency word next to a number, a price), so a
  zoom popup at "100%" or a slider at "250" just runs (Rev 2 item 3). Human 2026-12-26 (a sign-up form asked
  spend on every field click): year- and date-like numbers are never money on the wide reading, and a tap
  or pick on a form field (hc.safety.entry) reads only the picked item and a checkbox's or pop-up's own
  label (strong signals only).
- `check(action, ctx)`: `("money:press",)` when the action presses a control showing money: tap or pick on
  a resolved target; keys space (any modifiers) or a combo with return on a resolved, non-editable focus;
  put into a resolved, non-editable target (hc.safety.pressed). `("money:unreadable",)` when this module's
  own read of the target or focus fails (raises, or returns something that isn't a TargetInfo), and
  `("money:unreadable", "script:mixed")` when a word naming the pressed control mixes look-alike scripts
  (security fix M2: a Cyrillic pay word spelled with a Latin a; hc.safety.locale_words.mixed_script);
  AlwaysConfirmStage turns both into `name_floor.unknown`. An unresolved target or focus (None) is the
  classifier's `unknown-target`.
  One-way invariant (tested): spend_press is a part of money_press, so every money:press tap with Spends on
  is a `label.spends` or `label.unknown` deny with Spends off.
- `order_guard(labels)`: with Spends on, one synthetic priced press must tap `always_confirm.spend` through a
  fresh AlwaysConfirmStage, or it raises (hc.session.session runs it at import, step 2's guard).
"""

import re
from typing import Any

from hc.core.action import Action, Verb
from hc.core.match import FIELD_CAP, normalise
from hc.safety.entry import entry_control
from hc.safety.intent import TargetInfo, is_named
from hc.safety.label_words import money, strong_money
from hc.safety.locale_words import mixed_script
from hc.safety.pressed import name_fields, pressed

PRESS, UNREADABLE, MIXED = "money:press", "money:unreadable", "script:mixed"


def press_fields(target: TargetInfo, item: str = "") -> list[str]:
    """What money is read from on a pressed control: label, item, near (always) and value, each capped."""
    return [f[:FIELD_CAP] for f in (target.label, item, target.near, target.value) if f]


def money_press(target: TargetInfo, item: str = "") -> bool:
    """The label stage's wide reading of a pressed control."""
    fields = press_fields(target, item)
    return money(fields, normalise(" ".join(fields)))


# Human 2026-12-26: a year, a date or a step count is never money on the wide reading ("1990", "01/15/1990",
# "01/1990", "1990-01-15", "15.01.1990", "Step 1/3"); strong signals are read on the text as it is.
_DATES = re.compile(
    r"(?<![\d.,])(?:\d{1,4}[/.\-]\d{1,2}[/.\-]\d{1,4}|\d{1,2}/\d{1,4}|(?:19|20)\d{2})(?![\d,]|\.\d)"
)


PRICED_ENTRY = frozenset({"AXCheckBox", "AXPopUpButton"})  # a web button with aria-haspopup is a pop-up


def _wide(fields: list[str]) -> bool:
    """label_words.money with year- and date-like numbers taken out (strong signals read first, untouched)."""
    if strong_money(fields, normalise(" ".join(fields))):
        return True
    kept = [k for k in (_DATES.sub(" ", f) for f in fields) if k.strip()]
    return bool(kept) and money(kept, normalise(" ".join(kept)))


def spend_press(target: TargetInfo, item: str = "", *, entry: bool = False) -> bool:
    """The always-confirm reading: wide on the control's name, strong only on its value and named near.
    `entry`: a tap or pick on a form field (hc.safety.entry) reads only the picked item, and a checkbox's or
    pop-up's own label for strong signals ("I agree to pay $9.99 per month" ticks an agreement to be charged;
    a web "Pay $49.99" button with aria-haspopup reads as a pop-up)."""
    if entry:
        box = target.label[:FIELD_CAP] if target.role in PRICED_ENTRY and target.label else ""
        picked = bool(item) and _wide([item[:FIELD_CAP]])
        return picked or (bool(box) and strong_money([box], normalise(box)))
    named = is_named(target, item)
    name = [f[:FIELD_CAP] for f in (target.label, item, None if named else target.near) if f]
    extra = [f[:FIELD_CAP] for f in (target.value, target.near if named else None) if f]
    if name and _wide(name):
        return True
    return any(strong_money([f], normalise(f)) for f in extra)


def check(action: Action, ctx: Any) -> tuple[str, ...]:
    try:
        target, item, ok = pressed(action, ctx.resolver)
        if not ok:
            return (UNREADABLE,)
        if target is None:
            return ()
        if any(mixed_script(f) for f in name_fields(target, item)):
            return (UNREADABLE, MIXED)  # M2: a look-alike spelling can't be read, as money or as a send
        entry = action.verb in (Verb.TAP, Verb.PICK) and entry_control(target)  # human 2026-12-26
        return (PRESS,) if spend_press(target, item, entry=entry) else ()
    except Exception:
        return (UNREADABLE,)


class _GuardView:
    """The order guard's fixed view: one priced "Continue" button."""

    def resolve(self, ref: str) -> TargetInfo:
        return TargetInfo(role="AXButton", label="Continue", value="$4.99", context="none", in_web=False)

    def focused(self) -> None:
        return None

    def grant_view(self) -> bool:
        return False


def order_guard(labels: Any) -> None:
    """Spends can't be on unless a priced press taps `always_confirm.spend` (F188 step 2). No IO."""
    if getattr(labels, "spends", False) is not True:
        return
    from hc.core.ids import ActionId, AgentId, TurnId
    from hc.core.refs import AgentRef, AppRef
    from hc.safety.confirm_rules import ConfirmRules
    from hc.safety.gate import GateContext, Mode, Outcome
    from hc.safety.stages import SPEND, AlwaysConfirmStage

    agent = AgentRef(id=AgentId("agt_guard"), name="guard")
    app = AppRef(bundle_id="com.example.Guard", pid=1, name="G")
    action = Action(id=ActionId.new(), agent=agent, app=app, verb=Verb.TAP, target="e1", args={},
                    turn=TurnId("trn_guard"))  # fmt: skip
    ctx = GateContext(resolver=_GuardView(), mode=Mode.REHEARSAL)  # ui_language None: not English
    result = AlwaysConfirmStage(ConfirmRules(send_taps=True, editors=frozenset()))(action, ctx)
    if result.outcome is not Outcome.CONFIRM_MUST or SPEND not in result.rule_ids:
        raise RuntimeError("Spends is on but a priced press doesn't tap always_confirm.spend (F188 order)")


__all__ = ["PRESS", "UNREADABLE", "check", "money_press", "order_guard", "press_fields", "spend_press"]
