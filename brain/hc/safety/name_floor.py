"""Name floor (spec S-2, F039): the last gate stage, and one that does not trust the classifier.

Whatever the classifier (F012) or always-confirm (F038) decided, pressing a control whose name says send,
delete, pay or submit asks first. It reads the target itself through `intent.lookup` and never calls
`classify`: a classifier bug can't lower it. It only ever raises to `confirm_must`; the gate's
most-restrictive merge means no later stage can lower it either.

Checked: every verb that isn't in EXEMPT (tap, pick, keys, put today, and any future verb). Exempt verbs
don't press anything (`launch` is hard-deny's and scope's). The words are the label, the picked item, and
`near` only when the label doesn't name the control (`intent.is_named`: blank, a placeholder like "Button",
an SF Symbol name or under 2 alphanumerics).
- `keys` presses when its main key is space or return (any modifiers). A text-field focus is skipped
  (typing; always-confirm owns return-sends). Space checks the focused control. Return presses the
  default button wherever focus is, so it always confirms: the floor word's id when the focus names one,
  else `name_floor.unknown`.
- `put` into a text field is typing (always-confirm's). `put` on anything else (a button, no role, an
  unresolvable target) is checked like a tap: a typed space can press a focused button.

Matching: camelCase (lower->upper) and letter<->digit boundaries are split before normalising
("SendNow" -> "Send Now"; "PayPal" -> "pay" over-matches, accepted); the raw text is matched too. Blank
fillers (Braille blank, Hangul fillers) are read both as dropped and as a word gap. Then
`core.match.normalise` (look-alikes, zero-width, fullwidth, narrow spaces, casefold). A floor word matches
as a whole word or at the end of a word ("Resend", "Prepay", "Undelete"; F012 leaves resend to the floor),
or at the start of a word only when the rest is a listed run-on suffix ("SENDNOW", "deleteall",
"SUBMITORDER"; RUN_ON_SUFFIXES). Other word starts don't match ("Sender", "Paywall", "Submitted",
"Deleted Items"). Known gap, narrowed: an all-caps run-on with an unlisted tail ("SENDTOBOB") is missed.
"payment", "purchase", "checkout", "place order" are left to the classifier (spec S-4 list), not the floor.
English only, by design: the floor ignores `ui_language`; other languages are always-confirm's
(`non_english_ui`, `unknown-language`).

Fails closed: an unresolvable target or focus, malformed data, no target, an unparseable combo, or bidi
controls in a field (they can reorder what the user sees: "<RLO>DNES") -> `name_floor.unknown`; a field
over FIELD_CAP -> `name_floor.oversized`. Ids and reasons never carry screen text. Since F187 (security
review H1) a pressed control's value is read for both too, and so are the label and near text of a field
typed into. ADR 0081: `name_floor.send` / `submit` just run with `note:always_confirm.send_asked` when the
user's own words asked for the send (hc.safety.asked_gate.send_runs). Send flip (ADR 0055 § 1): with
`send_taps` False (a rules copy, never shipped) `name_floor.send`
and `name_floor.submit` just run with a `note:always_confirm.send` reason; every other floor id still asks.

Autonomy (human 2026-12-22, ADR 0067): with `asks.delete` False `name_floor.delete` just runs with a
`note:name_floor.delete`; with `asks.unreadable` False a tap into a text field or area in a normal window
whose only unreadable fact is a long value (`long_text_tap`) just runs with `note:name_floor.oversized`
(its name is still checked). An unresolved target, a failed read, a Return (the default button), bidi, an
oversized name and the send and pay words still ask (unresolved targets are hard-deny's `secure-unknown`
first).

The floor words are a hard-coded frozenset, on purpose: unlike plan.md section 6's other rules, the floor
must not be editable data. F045 (risk) must never re-emit these words under another rule id.
"""

import dataclasses
import re
import unicodedata

from hc.core.action import Action, Verb
from hc.core.match import BLANKS, FIELD_CAP, normalise
from hc.safety import confirm_rules
from hc.safety.asked_gate import NOTE_RULE as ASKED_NOTE
from hc.safety.asked_gate import send_runs
from hc.safety.confirm_rules import SEND_RULE, Asks
from hc.safety.gate import NOTE, GateContext, Outcome, StageResult
from hc.safety.hard_deny import vision_pointer, vision_typing
from hc.safety.intent import EDITABLE_ROLES, TargetInfo, is_named, lookup, normalise_combo
from hc.safety.long_text import BIDI_CONTROLS as BIDI_CONTROLS
from hc.safety.long_text import long_text_tap

FLOOR_WORDS = ("send", "delete", "pay", "submit")  # rule id order
NAME_FLOOR_RULES = frozenset(f"name_floor.{w}" for w in (*FLOOR_WORDS, "unknown", "oversized"))
EXEMPT = frozenset({Verb.SAY, Verb.ASK, Verb.DONE, Verb.FAIL, Verb.WAIT, Verb.SCROLL, Verb.FIND, Verb.LOOK,
                    Verb.LAUNCH, Verb.BRING_FORWARD, Verb.FILE,
                    Verb.INTEGRATION})  # fmt: skip  # FILE, INTEGRATION: no element (ADR 0079, 0085)
RUN_ON_SUFFIXES = frozenset({"now", "all", "message", "messages", "order", "orders", "it", "form", "payment",
                             "request", "email", "mail", "item", "items", "file", "files", "account",
                             "money"})  # fmt: skip
PRESS_KEYS = frozenset({"space", "return"})

COMBO_MAX = 200
_WORDS = "|".join(FLOOR_WORDS)
_TAILS = "|".join(sorted(RUN_ON_SUFFIXES, key=len, reverse=True))
_FLOOR = re.compile(rf"({_WORDS})(?![a-z0-9])")  # whole word or end of a word
_RUN_ON = re.compile(rf"(?<![a-z0-9])({_WORDS})(?:{_TAILS})(?![a-z0-9])")  # "sendnow", "deleteall"
_INVISIBLE = frozenset({"Mn", "Me", "Cf", "Cc"})  # skipped when looking for a boundary ("Send<ZWSP>Now")
_ALLOW = StageResult(Outcome.ALLOW)
_UNKNOWN = StageResult(Outcome.CONFIRM_MUST, ("name_floor.unknown",), ("floor:unresolved",))
_DEFAULT_BUTTON = StageResult(Outcome.CONFIRM_MUST, ("name_floor.unknown",), ("floor:return",))
_BIDI = StageResult(Outcome.CONFIRM_MUST, ("name_floor.unknown",), ("floor:bidi",))
_OVERSIZED = StageResult(Outcome.CONFIRM_MUST, ("name_floor.oversized",), ("floor:oversized",))
_SEND_IDS = frozenset({"name_floor.send", "name_floor.submit"})  # the send class (ADR 0055 § 1)
_SEND_NOTE = f"{NOTE}{SEND_RULE}"
_DELETE_ID, _OVERSIZED_ID = "name_floor.delete", "name_floor.oversized"


def split_words(text: str) -> str:
    """Space at lower->upper and letter<->digit boundaries and for blank fillers ("SendNow2" -> "Send Now
    2"). All caps stay together."""
    out: list[str] = []
    prev = ""
    for c in text:
        if c in BLANKS:
            out.append(" ")
            prev = ""
            continue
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
    words = normalise(text if split == text else f"{text} {split}")
    return frozenset(_FLOOR.findall(words)) | frozenset(_RUN_ON.findall(words))


def _unreadable(fields: tuple[str | None, ...]) -> StageResult | None:
    raw = [f for f in fields if f]
    if any(len(f) > FIELD_CAP for f in raw):
        return _OVERSIZED
    if any(not BIDI_CONTROLS.isdisjoint(f) for f in raw):
        return _BIDI
    return None


# fix-actions: Unicode isolates (LRI, RLI, FSI, PDI). macOS and Catalyst apps wrap every substituted name or
# number in a localized string in FSI ... PDI ("Message \u2068+91 72083 53261\u2069" in WhatsApp's compose
# field), and an isolate reorders only its own run, never the text around it. Typing a draft into such a field
# never asks for that (the send is gated on its own); overrides and embeddings (RLO, RLE) still ask, and a
# press still reads every bidi control.
_ISOLATES = dict.fromkeys(map(ord, "\u2066\u2067\u2068\u2069"))


def _isolates_out(text: str | None) -> str | None:
    return text.translate(_ISOLATES) if text else text


def _check(target: TargetInfo, item: str) -> StageResult:
    unreadable = _unreadable((target.value,))  # F187 H1: a value hiding a reordered price or word
    if unreadable is not None:
        return unreadable
    raw = [f for f in (target.label, target.near, item) if f]
    if any(len(f) > FIELD_CAP for f in raw):
        return _OVERSIZED
    if any(not BIDI_CONTROLS.isdisjoint(f) for f in raw):
        return _BIDI
    near = None if is_named(target) else target.near
    hits: set[str] = set()
    where: list[str] = []
    for name, text in (("label", target.label), ("item", item), ("near", near)):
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
    result = _check(focused, "")
    if "return" in pressed and result.outcome is Outcome.ALLOW:
        return _DEFAULT_BUTTON  # Return presses the default button, whatever has focus
    return result


def _item(action: Action) -> str | None:
    item = action.args.get("item", "")
    if isinstance(item, int) and not isinstance(item, bool):
        return str(item)
    return item if isinstance(item, str) else None


class NameFloorStage:
    name = "name_floor"

    def __init__(self, *, send_taps: bool = True, asks: Asks | None = None) -> None:
        if type(send_taps) is not bool:
            raise TypeError("send_taps must be a bool")
        self.send_taps = send_taps
        self.asks = asks if asks is not None else confirm_rules.default_rules().asks
        if type(self.asks) is not Asks:
            raise TypeError("NameFloorStage needs Asks")

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        result = self._floor(action, ctx)
        if result.outcome is not Outcome.CONFIRM_MUST:
            return result
        notes: list[str] = []
        kept = result.rule_ids
        if not self.send_taps and not _SEND_IDS.isdisjoint(kept):
            kept = tuple(r for r in kept if r not in _SEND_IDS)
            notes.append(_SEND_NOTE)
        if not _SEND_IDS.isdisjoint(kept) and send_runs(action, ctx):  # ADR 0081: the user asked for it
            kept = tuple(r for r in kept if r not in _SEND_IDS)
            notes.append(f"{NOTE}{ASKED_NOTE}")
        if not self.asks.delete and _DELETE_ID in kept:  # ADR 0067: the delete word just runs
            kept = tuple(r for r in kept if r != _DELETE_ID)
            notes.append(f"{NOTE}{_DELETE_ID}")
        if kept:
            return StageResult(Outcome.CONFIRM_MUST, kept, (*result.reasons, *notes))
        return StageResult(Outcome.ALLOW, (), tuple(notes))

    def _floor(self, action: Action, ctx: GateContext) -> StageResult:
        if action.verb in EXEMPT:
            return _ALLOW
        if action.verb == Verb.KEYS:
            return _keys(action, ctx)
        ref = action.target
        if not isinstance(ref, str) or not ref:
            return _UNKNOWN
        target, ok = lookup(ctx.resolver, "resolve", ref)
        if not ok or target is None:
            if (action.verb == Verb.TAP and vision_pointer(ctx.resolver, action)) or (
                action.verb == Verb.PUT and vision_typing(ctx.resolver, action)
            ):
                return _ALLOW  # human 2026-12-23: a vision click where AX finds nothing (vision_pointer)
            return _UNKNOWN
        if action.verb == Verb.PUT:
            if target.role in EDITABLE_ROLES:  # typing: what the field is called must still be readable
                return _unreadable((_isolates_out(target.label), _isolates_out(target.near))) or _ALLOW
            return _check(target, "")
        item = _item(action)
        if item is None:
            return _UNKNOWN
        if not self.asks.unreadable and long_text_tap(action, target, ctx):  # ADR 0067
            result = _check(dataclasses.replace(target, value=None), item)  # the name is still read
            note = StageResult(Outcome.ALLOW, (), (f"{NOTE}{_OVERSIZED_ID}",))
            return note if result.outcome is Outcome.ALLOW else result
        return _check(target, item)


__all__ = ["EXEMPT", "FLOOR_WORDS", "NAME_FLOOR_RULES", "RUN_ON_SUFFIXES", "NameFloorStage", "floor_words",
           "long_text_tap",
           "split_words"]  # fmt: skip
