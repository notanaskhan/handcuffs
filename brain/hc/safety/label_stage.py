"""Permission-label stage (spec S-2, F040): right after hard-deny, before scope. Only ever allows or denies.

Labels are per agent (hc.safety.labels). None, `Labels()` and agent-less labels are all off; another agent's
labels deny `label.unknown`. Exempt verbs (say, ask, done, fail, wait) never touch an app and always pass.
With all four on the stage always allows, and every other stage still applies.

What each label off denies (the classifier's intent plus the stage's own simple reading of the verb, so it
doesn't depend on always-confirm details):
- reads: every app-touching verb (`label.reads`): you can't act on what you can't see. Taps, scroll, pick,
  launch, look and find included. Observe requests are refused before they are built (hc.act.observe).
- types: every `put`; keys that type (a printable key or space without cmd/ctrl), paste (cmd+v), cut or
  undo (cmd+x, cmd+z) or erase (delete, forward delete, any modifiers); tab when the focus is a text area
  or can't be read; anything the classifier calls typing.
- sends: the classifier's SEND class; the floor words send/submit (hc.safety.name_floor) in the label, the
  picked item, or `near` when the label doesn't name the control; any key combo with return (the default
  button, or a submit in a single-line field); `put` text with any line break; a send word in any language
  or a send icon on the pressed control (hc.safety.send.send_press, F188 H1).
- spends: the classifier's SPEND class, the floor word pay, and money on the control, its value or its near
  text (hc.safety.spend.money_press over hc.safety.label_words.money: a currency symbol, code or word, a
  price, a commit-to-pay word like bid, book, rent, tip, get, install, or a pay word in another language).
- types also: pressing an editing menu item (paste, cut, undo, redo, autofill, emoji, delete), keys the
  classifier can't place (or can't parse) while the focus is editable or unknown, and return in a text
  area or with an unknown focus; sends also: `put` text with a control or format character (tab, escape,
  zero-width, bidi).
Otherwise delete and quit are always-confirm's (F038) and credential entry is hard-deny's (F187), not labels.

Fails closed (`label.unknown`): with any label off, a classifier error, a resolver error, an unparseable
combo or an unknown verb. With sends or spends off, a press the stage can't read: no or unresolved target
or focus, a control named only by near text (`intent.is_named`), bidi controls, a field over FIELD_CAP,
letters the English words can't read (another script, a non-English UI language, or a word outside the
English UI allowlist), app shortcuts the classifier can't place, and
return with spends off (the default button may pay). A specific label id wins over `label.unknown`.
Reasons are our own ids, never screen text.

F186 (spec S-2a): a plain Return that `hc.safety.search_return.search_kind` places in a search field or a
pinned browser address bar is navigation: it adds no sends, types or default-button unsure finding (so Sends
off no longer denies it, and the Spends-off `label.unknown` is dropped on that path only). Every other Return
is read exactly as before.
"""

import unicodedata
from collections.abc import Iterable

from hc.core.action import Action, IntentClass, Verb
from hc.core.match import FIELD_CAP, normalise
from hc.safety import send, spend
from hc.safety.gate import GateContext, Outcome, StageResult
from hc.safety.hard_deny import EXEMPT
from hc.safety.intent import (
    EDITABLE_ROLES,
    LINE_BREAKS,
    MODIFIERS,
    TYPE_KEYS,
    TargetInfo,
    classify,
    is_named,
    lookup,
    normalise_combo,
)
from hc.safety.label_words import editing, unfamiliar
from hc.safety.labels import READS, SENDS, SPENDS, TYPES, UNKNOWN, granted
from hc.safety.name_floor import BIDI_CONTROLS, COMBO_MAX, floor_words
from hc.safety.search_return import STRUCT_KINDS, search_kind
from hc.safety.stages import is_english

# Findings: what the action would do, before the labels are looked at.
T, S, P, UNSURE, ERROR, UNPLACED = "types", "sends", "spends", "unsure", "error", "unplaced"
_ALLOW = StageResult(Outcome.ALLOW)
_INTENT = {IntentClass.TYPE: T, IntentClass.SEND: S, IntentClass.SPEND: P}
_FLOOR = {"send": S, "submit": S, "pay": P}
_ERRORS = frozenset(
    {"unknown-verb", "resolver-error", "keys:unknown-key", "keys:odd-combo", "keys:oversized"}
)
_UNPLACED = ("keys:shortcut:", "keys:unlisted:", "keys:function:")  # app shortcuts can send or pay
_EDIT_CMD = frozenset({"v", "x", "z"})  # paste, cut, undo
_ERASE = frozenset({"delete", "forwarddelete"})


def _deny(rule: str, *reasons: str) -> StageResult:
    return StageResult(Outcome.DENY, (rule,), reasons)


def _press(ctx: GateContext, target: TargetInfo | None, item: str = "") -> set[str]:
    """Reading a control that would be pressed, independent of the classifier."""
    if target is None:
        return {UNSURE}
    raw = [f for f in (target.label, target.near, target.value, item) if f]
    if any(len(f) > FIELD_CAP for f in raw) or any(not BIDI_CONTROLS.isdisjoint(f) for f in raw):
        return {UNSURE}
    named = is_named(target, item)
    found: set[str] = set()
    for text in (target.label, item, None if named else target.near):
        found |= {_FLOOR[w] for w in floor_words(text) if w in _FLOOR} if text else set()
    # Money reads the value and near text too, named or not (F188, through hc.safety.spend, the one-way
    # invariant with always-confirm's reading); floor words stay name-only.
    if spend.money_press(target, item):
        found.add(P)
    if send.send_press(target, item):
        found.add(S)  # F188 H1: a send word in any language or a send icon (always-confirm's reading)
    read = [f for f in (target.label, item, None if named else target.near, target.value) if f]
    words = normalise(" ".join(read))
    if editing(words):
        found.add(T)  # paste, cut, undo, autofill... change the text in a field
    # The English word lists can't read another UI language, a word they don't hold, or another script.
    if not is_english(ctx.ui_language) or not named or unfamiliar(words):
        found.add(UNSURE)
    if any(c.isalpha() and not c.isascii() for c in words):
        found.add(UNSURE)
    return found


def _breaks(text: str) -> bool:
    """Line breaks submit; control and format characters (tab, escape, zero-width, bidi) can too."""
    return not LINE_BREAKS.isdisjoint(text) or any(unicodedata.category(c) in ("Cc", "Cf") for c in text)


def _focus(ctx: GateContext) -> tuple[TargetInfo | None, bool]:
    return lookup(ctx.resolver, "focused")


def _keys(action: Action, ctx: GateContext) -> set[str]:
    combo = action.args.get("combo")
    pressed = normalise_combo(combo) if isinstance(combo, str) and len(combo) <= COMBO_MAX else None
    main = pressed - MODIFIERS if pressed is not None else frozenset()
    if pressed is None or len(main) != 1:
        return {ERROR}
    mods, key = pressed & MODIFIERS, next(iter(main))
    found: set[str] = set()
    if key in _ERASE or ("cmd" in mods and key in _EDIT_CMD):
        found.add(T)
    if not mods & {"cmd", "ctrl"} and (len(key) == 1 or key == "space"):
        found.add(T)
    if key in ("tab", "space", "return"):
        focus, ok = _focus(ctx)
        kind = search_kind(combo, focus, ok, action.app.bundle_id) if key == "return" else None
        if kind in STRUCT_KINDS:  # ADR 0072 security HIGH: a form submit may pay
            return found | {UNSURE}
        if kind is not None:
            return found  # F186: Return in a search field or a pinned address bar navigates
        if not ok:
            return found | {ERROR}
        editable = focus is not None and focus.role in EDITABLE_ROLES
        if key in ("tab", "return") and (focus is None or focus.role == "AXTextArea"):
            found.add(T)  # a tab or a newline typed into the text
        if key == "return":
            found |= {S, UNSURE}  # a submit in a field, or the default button, which may pay
        elif key == "space" and not editable:
            found |= _press(ctx, focus)
    return found


def _item(action: Action) -> str | None:
    item = action.args.get("item", "")
    if isinstance(item, int) and not isinstance(item, bool):
        return str(item)
    return item if isinstance(item, str) else None


def _target(action: Action, ctx: GateContext) -> tuple[TargetInfo | None, bool]:
    if not isinstance(action.target, str) or not action.target:
        return None, True
    return lookup(ctx.resolver, "resolve", action.target)


def _notifies(action: Action) -> bool:
    """A calendar move or delete whose stat reported other attendees (anything but a plain 0 counts)."""
    a = action.args
    return a.get("capability") == "calendar" and a.get("op") in ("move", "delete") and a.get("attendees") != 0


def _verb(action: Action, ctx: GateContext) -> set[str]:
    verb = action.verb
    if verb in (Verb.SCROLL, Verb.FIND, Verb.LOOK, Verb.LAUNCH, Verb.BRING_FORWARD, Verb.FILE):
        return (
            set()
        )  # FILE (ADR 0079): a `files` step types, sends and spends nothing; Reads off still denies
    if verb is Verb.INTEGRATION:  # ADR 0085: an event change that notifies attendees sends (Sends off denies)
        return {S} if _notifies(action) else set()
    if verb is Verb.KEYS:
        return _keys(action, ctx)
    if verb not in (Verb.TAP, Verb.PICK, Verb.PUT):
        return {ERROR}  # a verb this stage doesn't know
    target, ok = _target(action, ctx)
    if not ok:
        return {ERROR}
    if verb is Verb.PUT:
        text = action.args.get("text", "")
        found = {T} | ({S} if isinstance(text, str) and _breaks(text) else set())
        if target is None or target.role not in EDITABLE_ROLES:
            found |= _press(ctx, target)  # a typed space can press a focused button
        return found
    item = _item(action) if verb is Verb.PICK else ""
    return {ERROR} if item is None else _press(ctx, target, item)


def _classified(action: Action, ctx: GateContext) -> set[str]:
    try:
        result = classify(action, ctx.resolver)
        intent, reasons = result.intent, tuple(result.reasons)
    except Exception:
        return {ERROR}
    found = {_INTENT[intent]} if intent in _INTENT else set()
    if any(r in _ERRORS for r in reasons):
        found.add(ERROR)
    if any(r.startswith(TYPE_KEYS) for r in reasons):
        found.add(T)
    if any(r.startswith(_UNPLACED) for r in reasons):
        found |= {UNSURE, UNPLACED}
    return found


def findings(action: Action, ctx: GateContext) -> frozenset[str]:
    """What the action would do, as the stage reads it (the classifier's view and its own, together)."""
    try:
        own = _verb(action, ctx)
    except Exception:
        own = {ERROR}
    found = own | _classified(action, ctx)
    if action.verb is Verb.KEYS and found & {ERROR, UNPLACED}:
        focus, ok = _focus(ctx)  # a key we can't place may edit the text it lands in
        if not ok or focus is None or focus.role in EDITABLE_ROLES:
            found.add(T)
    return frozenset(found)


def _ids(found: Iterable[str], off: frozenset[str]) -> list[str]:
    rules = [(T, TYPES), (S, SENDS), (P, SPENDS)]
    return [rule for kind, rule in rules if kind in found and kind in off]


class LabelStage:
    name = "labels"

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        if action.verb in EXEMPT:
            return _ALLOW
        labels = granted(ctx.labels, action.agent)
        if labels is None:
            return _deny(UNKNOWN, "label:agent")
        off = frozenset(n for n in ("reads", T, S, P) if getattr(labels, n) is not True)
        if not off:
            return _ALLOW
        if "reads" in off:
            return _deny(READS, "label:reads")
        found = findings(action, ctx)
        ids = _ids(found, off)
        if ids:
            return StageResult(Outcome.DENY, tuple(ids), tuple(f"label:{r.split('.')[1]}" for r in ids))
        if ERROR in found:
            return _deny(UNKNOWN, "label:error")
        if UNSURE in found and off & {S, P}:
            return _deny(UNKNOWN, "label:unsure")
        return _ALLOW


__all__ = ["LabelStage", "findings"]
