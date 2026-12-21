"""Money presses are one spend tap (F188, spec S-4, ADR 0055 § 3). Single purpose: read the money on a control
that an action would press.

- `press_fields` / `money_press`: the label stage's reading (hc.safety.label_stage `_press`): label, picked
  item, near text (named or not) and value, through label_words.money (the wide reading).
- `spend_press`: the always-confirm reading. The label, the picked item and near text on an unnamed control
  (its only name) get the wide reading; the value and near text on a named control only strong signals
  (label_words.strong_money: a currency symbol, a code or currency word next to a number, a price), so a
  zoom popup at "100%" or a slider at "250" just runs (Rev 2 item 3).
- `check(action, ctx)`: `("money:press",)` when the action presses a control showing money: tap or pick on
  a resolved target; keys space (any modifiers) or a combo with return on a resolved, non-editable focus;
  put into a resolved, non-editable target. `("money:unreadable",)` when this module's own read of the target
  or focus fails (raises, or returns something that isn't a TargetInfo); AlwaysConfirmStage turns that into
  `name_floor.unknown`. An unresolved target or focus (None) is the classifier's `unknown-target`.
  One-way invariant (tested): spend_press is a part of money_press, so every money:press tap with Spends on
  is a `label.spends` or `label.unknown` deny with Spends off.
- `order_guard(labels)`: with Spends on, one synthetic priced press must tap `always_confirm.spend` through a
  fresh AlwaysConfirmStage, or it raises (hc.session.session runs it at import, step 2's guard).
"""

from typing import Any

from hc.core.action import Action, Verb
from hc.core.match import FIELD_CAP, normalise
from hc.safety.intent import EDITABLE_ROLES, MODIFIERS, TargetInfo, is_named, lookup, normalise_combo
from hc.safety.label_words import money, strong_money
from hc.safety.name_floor import COMBO_MAX

PRESS, UNREADABLE = "money:press", "money:unreadable"
_PRESS_KEYS = frozenset({"space", "return"})


def press_fields(target: TargetInfo, item: str = "") -> list[str]:
    """What money is read from on a pressed control: label, item, near (always) and value, each capped."""
    return [f[:FIELD_CAP] for f in (target.label, item, target.near, target.value) if f]


def money_press(target: TargetInfo, item: str = "") -> bool:
    """The label stage's wide reading of a pressed control."""
    fields = press_fields(target, item)
    return money(fields, normalise(" ".join(fields)))


def spend_press(target: TargetInfo, item: str = "") -> bool:
    """The always-confirm reading: wide on the control's name, strong only on its value and named near."""
    named = is_named(target, item)
    name = [f[:FIELD_CAP] for f in (target.label, item, None if named else target.near) if f]
    extra = [f[:FIELD_CAP] for f in (target.value, target.near if named else None) if f]
    if name and money(name, normalise(" ".join(name))):
        return True
    return any(strong_money([f], normalise(f)) for f in extra)


def _read(resolver: Any, method: str, *args: object) -> tuple[TargetInfo | None, bool]:
    target, ok = lookup(resolver, method, *args)
    return (target, True) if ok and (target is None or type(target) is TargetInfo) else (None, False)


def _pressed(action: Action, resolver: Any) -> tuple[TargetInfo | None, str, bool]:
    """(control that would be pressed, picked item, read ok). None: nothing pressed or not resolved."""
    verb = action.verb
    if verb is Verb.KEYS:
        combo = action.args.get("combo")
        keys = normalise_combo(combo) if isinstance(combo, str) and len(combo) <= COMBO_MAX else None
        if keys is None or not (keys - MODIFIERS) & _PRESS_KEYS:
            return None, "", True
        focus, ok = _read(resolver, "focused")
        return (None if focus is None or focus.role in EDITABLE_ROLES else focus), "", ok
    if verb not in (Verb.TAP, Verb.PICK, Verb.PUT) or not isinstance(action.target, str) or not action.target:
        return None, "", True
    target, ok = _read(resolver, "resolve", action.target)
    if verb is Verb.PUT and target is not None and target.role in EDITABLE_ROLES:
        return None, "", ok  # typing into a field presses nothing
    item = action.args.get("item", "") if verb is Verb.PICK else ""
    item = str(item) if isinstance(item, int) and not isinstance(item, bool) else item
    return target, item if isinstance(item, str) else "", ok


def check(action: Action, ctx: Any) -> tuple[str, ...]:
    try:
        target, item, ok = _pressed(action, ctx.resolver)
        if not ok:
            return (UNREADABLE,)
        return (PRESS,) if target is not None and spend_press(target, item) else ()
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
