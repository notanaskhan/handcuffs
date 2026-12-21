"""Which control an action would press (F188; shared by hc.safety.spend and hc.safety.send). Single purpose.

`pressed(action, resolver)` -> (control, picked item, read ok):
- tap or pick on a resolved target (pick includes the item);
- keys whose main keys include space or return (any modifiers) on a resolved, non-editable focus;
- put into a resolved, non-editable target (a typed space can press it).
Anything else presses nothing: (None, "", True). A read that raises or returns something that isn't a
TargetInfo is (None, "", False); an unresolved target or focus (None) is the classifier's `unknown-target`.
`name_fields(target, item)`: what names a pressed control: its label, the picked item and, when those don't
name it (`intent.is_named`), its near text. Each capped at FIELD_CAP.
"""

from typing import Any

from hc.core.action import Action, Verb
from hc.core.match import FIELD_CAP
from hc.safety.intent import EDITABLE_ROLES, MODIFIERS, TargetInfo, is_named, lookup, normalise_combo
from hc.safety.name_floor import COMBO_MAX

PRESS_KEYS = frozenset({"space", "return"})


def _read(resolver: Any, method: str, *args: object) -> tuple[TargetInfo | None, bool]:
    target, ok = lookup(resolver, method, *args)
    return (target, True) if ok and (target is None or type(target) is TargetInfo) else (None, False)


def pressed(action: Action, resolver: Any) -> tuple[TargetInfo | None, str, bool]:
    """(control that would be pressed, picked item, read ok). None: nothing pressed or not resolved."""
    verb = action.verb
    if verb is Verb.KEYS:
        combo = action.args.get("combo")
        keys = normalise_combo(combo) if isinstance(combo, str) and len(combo) <= COMBO_MAX else None
        if keys is None or not (keys - MODIFIERS) & PRESS_KEYS:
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


def name_fields(target: TargetInfo, item: str = "") -> list[str]:
    named = is_named(target, item)
    return [f[:FIELD_CAP] for f in (target.label, item, None if named else target.near) if f]


__all__ = ["PRESS_KEYS", "name_fields", "pressed"]
