"""A tap into a long note just runs (ADR 0067, human 2026-12-22; security pass 2026-12-22 LOW). Single
purpose: decide whether a tap's only unreadable fact is a long value in a native text field or area.

`long_text_tap(action, target, ctx)` is True only for a tap on a resolved, non-secure AXTextArea or
AXTextField (not a combo box) that is native (`in_web` exactly False: a web page could hide a price past the
cap), in a normal window (its context exactly "none" and the view shows no dialog, sheet, popover or consent
row: `grant_view()` exactly False), whose value is longer than FIELD_CAP and holds no bidi controls, and
whose label and near text are readable (within the cap, no bidi controls). Anything else, or any error, is
False (the floor asks). The name floor still reads the control's name for send, pay and delete words.
"""

from typing import Any

from hc.core.action import Action, Verb
from hc.core.match import FIELD_CAP
from hc.safety.intent import TargetInfo

LONG_TEXT_ROLES = frozenset({"AXTextArea", "AXTextField"})
# Controls that can make text display right to left (RLE, RLO, RLI, FSI): "<RLO>DNES" shows as "SEND". The
# left-to-right ones (LRE, LRO, LRI, PDF, PDI) can't reverse a word and are routine (live 2026-12-25: a mail
# app's Send button is "Send <LRE>(Cmd+Enter)<PDF>"), so they no longer make a name unreadable. The one set
# (hc.safety.name_floor re-exports it).
BIDI_CONTROLS = frozenset("\u202b\u202e\u2067\u2068")


def _normal_view(ctx: Any) -> bool:
    try:
        return ctx.resolver.grant_view() is False
    except Exception:
        return False


def long_text_tap(action: Action, target: TargetInfo | None, ctx: Any) -> bool:
    try:
        if action.verb is not Verb.TAP or type(target) is not TargetInfo or target.secure is not False:
            return False
        if target.role not in LONG_TEXT_ROLES or target.context != "none" or target.in_web is not False:
            return False
        value, names = target.value, [f for f in (target.label, target.near) if f]
        if not value or len(value) <= FIELD_CAP or not BIDI_CONTROLS.isdisjoint(value):
            return False
        if any(len(f) > FIELD_CAP or not BIDI_CONTROLS.isdisjoint(f) for f in names):
            return False
        return _normal_view(ctx)
    except Exception:
        return False


__all__ = ["LONG_TEXT_ROLES", "long_text_tap"]
