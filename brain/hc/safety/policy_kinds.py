"""Which policy kind a line action is (docs/policy.md, hc.safety.policy). Pure; never raises.

- tap / pick: `click`, plus `close` or `quit` when the classifier calls the press a close (a close button, a
  Close Tab item) or a quit (a Quit item): a press is always a click too.
- file (ADR 0079): `file_read` (list, reveal, stat), `file_open`, `file_change` (new_folder, move, rename,
  zip, screenshot), `file_trash`; an unknown operation is `file_trash` (the strictest).
- integration (ADR 0085): `calendar_read` (list, stat), `calendar_change` (create, move, delete),
  `reminders_read`, `reminders_change` (create, complete), `contacts_read`; unknown: `calendar_change`.
- put: `type`. scroll: `scroll`. launch: `open_app`. bring_forward: `switch_app`. look, find, wait, say,
  ask, done, fail: `read`.
- keys, by the combo: any Return (also enter, cmd+return) -> `return`; escape, tab, shift+tab, the arrows
  with no cmd / ctrl / alt -> `escape`; cmd+w, cmd+shift+w, cmd+alt+w -> `close`; cmd+q -> `quit`; cmd+tab,
  ctrl+left, ctrl+right -> `switch_app`; a no-text browser / window shortcut (hard_deny.NO_TEXT_SHORTCUTS)
  -> `shortcut`; a key that types or edits (a printable key with no cmd / ctrl, delete, forward delete;
  or cmd+v, cmd+x, paste-and-match) -> `type`; space (it presses a focused control) and anything else
  (or a combo we can't name) -> `key`.
"""

from hc.core.action import Action, IntentClass, Verb
from hc.safety.close import close_combo
from hc.safety.intent import MODIFIERS, classify, normalise_combo
from hc.safety.policy import CU_KINDS, Kind

K = Kind
_READS = frozenset({Verb.LOOK, Verb.FIND, Verb.WAIT, Verb.SAY, Verb.ASK, Verb.DONE, Verb.FAIL})
_ESCAPES = frozenset({"escape", "tab", "up", "down", "left", "right"})
_EDITING = frozenset({"delete", "forwarddelete"})  # space presses a focused control: `key`
_PASTES = frozenset({frozenset({"cmd", "v"}), frozenset({"cmd", "x"}), frozenset({"cmd", "shift", "v"}),
                     frozenset({"cmd", "alt", "shift", "v"})})  # fmt: skip
_SWITCHES = frozenset({frozenset({"cmd", "tab"}), frozenset({"cmd", "shift", "tab"}),
                       frozenset({"ctrl", "left"}), frozenset({"ctrl", "right"})})  # fmt: skip


FILE_KINDS = {m.removeprefix("files."): k for m, k in CU_KINDS.items() if m.startswith("files.")}
_INTEGRATION_CAPS = ("calendar.", "reminders.", "contacts.")
INTEGRATION_KINDS = {m: k for m, k in CU_KINDS.items() if m.startswith(_INTEGRATION_CAPS)}


def key_kind(combo: object) -> Kind:
    """The kind of a `keys` combo."""
    from hc.safety.hard_deny import NO_TEXT_SHORTCUTS  # hard_deny imports the gate's peers

    pressed = normalise_combo(combo) if isinstance(combo, str) and len(combo) <= 200 else None
    if pressed is None:
        return K.KEY
    main, mods = pressed - MODIFIERS, pressed & MODIFIERS
    if len(main) != 1:
        return K.KEY
    (key,) = main
    if key == "return":
        return K.RETURN
    if key in _ESCAPES and not mods & {"cmd", "ctrl", "alt"}:
        return K.ESCAPE
    if close_combo(frozenset(mods), key):
        return K.CLOSE
    if pressed == frozenset({"cmd", "q"}):
        return K.QUIT
    if pressed in _SWITCHES:
        return K.SWITCH_APP
    if pressed in NO_TEXT_SHORTCUTS:
        return K.SHORTCUT
    typing = not mods & {"cmd", "ctrl"} and len(key) == 1
    if typing or key in _EDITING or pressed in _PASTES:
        return K.TYPE
    return K.KEY


def base_kind(action: Action) -> Kind:
    try:
        verb = action.verb
        if verb in (Verb.TAP, Verb.PICK):
            return K.CLICK  # press_kind refines it with the resolver
        if verb is Verb.PUT:
            return K.TYPE
        if verb is Verb.KEYS:
            return key_kind(action.args.get("combo"))
        if verb is Verb.SCROLL:
            return K.SCROLL
        if verb is Verb.LAUNCH:
            return K.OPEN_APP
        if verb is Verb.BRING_FORWARD:
            return K.SWITCH_APP
        if verb in _READS:
            return K.READ
        if verb is Verb.FILE:  # ADR 0079: by the operation; an unknown one is the strictest file kind
            return FILE_KINDS.get(str(action.args.get("op")), K.FILE_TRASH)
        if verb is Verb.INTEGRATION:  # ADR 0085: by capability and operation; unknown: a calendar change
            member = f"{action.args.get('capability')}.{action.args.get('op')}"
            return INTEGRATION_KINDS.get(member, K.CALENDAR_CHANGE)
    except Exception:
        return K.KEY
    return K.KEY


def press_kinds(action: Action, resolver: object) -> tuple[Kind, ...]:
    """The kinds of an action read with the resolver. A tap or pick is always a `click`, plus `close` or
    `quit` when the classifier calls the press one (security review 2026-12-23 HIGH: "Close and Allow" or
    "Install and Restart" must keep the click's deny or ask; `decide` takes the strictest kind)."""
    if action.verb not in (Verb.TAP, Verb.PICK):
        return (base_kind(action),)
    try:
        intent = classify(action, resolver).intent  # type: ignore[arg-type]
    except Exception:
        return (K.CLICK,)
    if intent is IntentClass.CLOSE:
        return (K.CLICK, K.CLOSE)
    if intent is IntentClass.QUIT:
        return (K.CLICK, K.QUIT)
    return (K.CLICK,)
