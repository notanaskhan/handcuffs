"""Name floor (spec S-2, F039): the last gate stage, and one that does not trust the classifier.

Whatever the classifier (F012) or always-confirm (F038) decided, pressing a control whose name says send,
delete, pay or submit asks first. It reads the target itself through `intent.lookup` and never calls
`classify`: a classifier bug can't lower it. It only ever raises to `confirm_must`; the gate's
most-restrictive merge means no later stage can lower it either.

Checked: every verb that isn't in EXEMPT (tap, pick, keys today, and any future verb). Exempt verbs don't
press anything (`put` types and is always-confirm's job; `launch` is hard-deny's and scope's). `keys`
presses only when its main key is space or return (any modifiers); then the focused element is checked
unless it is a text field (typing a space). The words are the label, the picked item, and `near` only when
the label doesn't name the control (`intent.is_named`: blank, a placeholder like "Button", an SF Symbol name
or under 2 alphanumerics).

Matching: camelCase (lower->upper) and letter<->digit boundaries are split before normalising
("SendNow" -> "Send Now"; "PayPal" -> "pay" over-matches, accepted); the raw text is matched too. Then
`core.match.normalise` (look-alikes, zero-width, fullwidth, narrow spaces, casefold). A floor word matches
as a whole word or at the end of a word ("Resend", "Prepay", "Undelete"; F012 leaves resend to the floor),
never at the start ("Sender", "Paywall", "Submitted", "Deleted Items"). Known gap: all-caps run-ons
("SENDNOW") aren't split. English only, by design: the floor ignores `ui_language`; other languages
are always-confirm's (`non_english_ui`, `unknown-language`).

Fails closed: an unresolvable target or focus, malformed data, no target, or an unparseable combo ->
`name_floor.unknown`; a field over FIELD_CAP -> `name_floor.oversized`. Ids and reasons never carry
screen text.

The floor words are a hard-coded frozenset, on purpose: unlike plan.md section 6's other rules, the floor
must not be editable data. F045 (risk) must never re-emit these words under another rule id.
"""

import re
import unicodedata

from hc.core.action import Action, Verb
from hc.core.match import FIELD_CAP, normalise
from hc.safety.gate import GateContext, Outcome, StageResult
from hc.safety.intent import EDITABLE_ROLES, TargetInfo, is_named, lookup, normalise_combo

FLOOR_WORDS = ("send", "delete", "pay", "submit")  # rule id order
NAME_FLOOR_RULES = frozenset(f"name_floor.{w}" for w in (*FLOOR_WORDS, "unknown", "oversized"))
EXEMPT = frozenset({Verb.SAY, Verb.ASK, Verb.DONE, Verb.FAIL, Verb.WAIT, Verb.PUT, Verb.SCROLL, Verb.FIND,
                    Verb.LOOK, Verb.LAUNCH})  # fmt: skip
PRESS_KEYS = frozenset({"space", "return"})
COMBO_MAX = 200
_FLOOR = re.compile(r"(" + "|".join(FLOOR_WORDS) + r")(?![a-z0-9])")  # whole word or end of a word
_INVISIBLE = frozenset({"Mn", "Me", "Cf", "Cc"})  # skipped when looking for a boundary ("Send<ZWSP>Now")
_ALLOW = StageResult(Outcome.ALLOW)
_UNKNOWN = StageResult(Outcome.CONFIRM_MUST, ("name_floor.unknown",), ("floor:unresolved",))
_OVERSIZED = StageResult(Outcome.CONFIRM_MUST, ("name_floor.oversized",), ("floor:oversized",))


def split_words(text: str) -> str:
    """Space at lower->upper and letter<->digit boundaries ("SendNow2" -> "Send Now 2"). All caps stay."""
    out: list[str] = []
    prev = ""
    for c in text:
        if unicodedata.category(c) in _INVISIBLE:
            out.append(c)
            continue
        if prev and (
            (prev.islower() and c.isupper())
            or (prev.isalpha() and c.isdigit())
            or (prev.isdigit() and c.isalpha())
        ):
            out.append(" ")
        out.append(c)
        prev = c
    return "".join(out)


def floor_words(text: str) -> frozenset[str]:
    """The floor words in one untrusted field (normalised once: raw and split readings together)."""
    text = text[:FIELD_CAP]
    split = split_words(text)
    found = _FLOOR.findall(normalise(text if split == text else f"{text} {split}"))
    return frozenset(found)


def _check(target: TargetInfo, item: str) -> StageResult:
    near = None if is_named(target) else target.near
    fields = {"label": target.label, "item": item, "near": near}
    if any(len(f) > FIELD_CAP for f in (target.label, target.near, item) if f):
        return _OVERSIZED
    hits: set[str] = set()
    where: list[str] = []
    for name, text in fields.items():
        found = floor_words(text) if text else frozenset()
        if found:
            hits |= found
            where.append(f"floor:{name}")
    if not hits:
        return _ALLOW
    return StageResult(Outcome.CONFIRM_MUST, tuple(f"name_floor.{w}" for w in FLOOR_WORDS if w in hits),
                       tuple(where))  # fmt: skip


def _keys(action: Action, ctx: GateContext) -> StageResult:
    combo = action.args.get("combo")
    if not isinstance(combo, str) or len(combo) > COMBO_MAX:
        return _UNKNOWN
    pressed = normalise_combo(combo)
    if pressed is None:
        return _UNKNOWN
    if not pressed & PRESS_KEYS:
        return _ALLOW
    focused, ok = lookup(ctx.resolver, "focused")
    if not ok or focused is None:
        return _UNKNOWN
    if focused.role in EDITABLE_ROLES:
        return _ALLOW  # a space or return typed into a field; always-confirm owns return-sends
    return _check(focused, "")


class NameFloorStage:
    name = "name_floor"

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        if action.verb in EXEMPT:
            return _ALLOW
        if action.verb == Verb.KEYS:
            return _keys(action, ctx)
        ref = action.target
        if not isinstance(ref, str) or not ref:
            return _UNKNOWN
        target, ok = lookup(ctx.resolver, "resolve", ref)
        if not ok or target is None:
            return _UNKNOWN
        item = action.args.get("item", "")
        if isinstance(item, int) and not isinstance(item, bool):
            item = str(item)
        if not isinstance(item, str):
            return _UNKNOWN
        return _check(target, item)


__all__ = ["EXEMPT", "FLOOR_WORDS", "NAME_FLOOR_RULES", "NameFloorStage", "floor_words", "split_words"]
