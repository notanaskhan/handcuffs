"""Trusted confirm-card fields (F138; F047 security review, ADR 0027).

`ActionLine` is what the card's `action:` line shows, built from the decided Action alone: its verb, its
element ref and only the args whose values come from a closed vocabulary or a strict pattern (the put
position, the keys combo exactly as posted, the scroll direction and amount, the wait time). Free text (put
text, pick item, launch app name, say/ask/find/done/fail text) is never part of it: the line only names the
field, and the value is shown in the card's escaped untrusted block. `Why` is one trusted reason, built from
a gate rule id through the fixed WHY table. Neither ever comes from screen text or the resolver.

Each verb has a fixed target rule and a fixed key set; anything else raises ValueError, so a request whose
action can't be shown can't be built (no card, so no Yes). The args mapping is never iterated, and
`ActionLine.render()` re-checks its own output against a strict ASCII pattern. Every leaf is a str, int,
None or Verb, so F153 maps the fields 1:1 to JSON.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from hc.core.action import Action, Verb
from hc.safety.integration_body import ACTION_KEYS

WHY: Final = {
    "always_confirm.send": "sends",
    "always_confirm.delete": "deletes",
    "always_confirm.quit": "quits an app",
    "always_confirm.close": "closes a tab or window",
    "always_confirm.spend": "spends money",
    "always_confirm.credential": "enters a credential",
    "always_confirm.newline": "typed text has a line break",
    "always_confirm.uncertain": "not sure what this does",
    "always_confirm.non_english_ui": "button language not checked",
    "always_confirm.non_english_field": "field language not checked",
    "always_confirm.grant": "grants access or runs something",
    "always_confirm.overwrite": "replaces an existing file",
    "name_floor.send": "target is named Send",
    "name_floor.delete": "target is named Delete",
    "name_floor.pay": "target is named Pay",
    "name_floor.submit": "target is named Submit",
    "name_floor.unknown": "target name unclear",
    "name_floor.oversized": "target name too long to check",
    "risk.reversible_change": "easy to undo",
    "risk.select_all_erase": "erases a selection",
    "risk.high_risk_app": "high-risk app",
    "risk.password_manager": "password manager",
    "risk.unsure": "not sure what this does",
    "risk.error": "risk check failed",
    "risk.model_ask": "the decision model asks",
    "focus_change.ask_first": "brings the app forward (you asked to be asked)",
}
RULE_ID: Final = re.compile(r"[a-z_]+\.[a-z0-9_]+")
REF: Final = re.compile(r"e[0-9]{1,6}")
COMBO: Final = re.compile(r"[a-z0-9+]{1,40}")  # the wire Combo pattern; shown exactly as posted
LINE: Final = re.compile(r"[a-z]+( [a-z0-9+()]+)*")  # render() backstop: strict ASCII, one line
AT: Final = ("end", "start", "selection", "replace")
DIRECTIONS: Final = ("up", "down", "left", "right")
SCROLL_MAX, WAIT_MAX_MS = 50, 2000  # the parser's caps
TEXT_VERBS: Final = frozenset({Verb.FIND, Verb.ASK, Verb.SAY, Verb.DONE, Verb.FAIL})
NEEDS_REF: Final = frozenset({Verb.TAP, Verb.PUT, Verb.PICK})
INTEGRATION_KEYS: Final = ACTION_KEYS - {"cu"}  # ADR 0085: hc.safety.integration_body
KEYS: Final[dict[Verb, frozenset[str]]] = {
    Verb.TAP: frozenset(),
    Verb.LOOK: frozenset(),
    Verb.PUT: frozenset({"text", "at"}),
    Verb.PICK: frozenset({"item"}),
    Verb.KEYS: frozenset({"combo"}),
    Verb.SCROLL: frozenset({"direction", "amount"}),
    Verb.LAUNCH: frozenset({"app"}),
    Verb.WAIT: frozenset({"ms"}),
    Verb.BRING_FORWARD: frozenset(),  # F053: the card's line is "bring forward"; the app is its own field
    # ADR 0079: a `files` step: the line shows the operation and the item count; the summary ("Move 12 items
    # from Downloads to the Trash?") goes in the untrusted block (folder names are the user's file names)
    Verb.FILE: frozenset(
        {
            "op",
            "purpose",
            "paths",
            "dest",
            "name",
            "window",
            "count",
            "folder",
            "overwrite",
            "runnable",
            "items",
            "summary",
        }
    ),
    # ADR 0085: an integration step: the line shows the capability and the operation; the summary ("Move
    # "Design review" (Thu 25 Dec 15:00-16:00) to ...?") goes in the untrusted block
    Verb.INTEGRATION: INTEGRATION_KEYS,
    **{v: frozenset({"text"}) for v in TEXT_VERBS},
}
FREE_TEXT: Final = {
    Verb.PUT: "text",
    Verb.PICK: "item",
    Verb.LAUNCH: "app",
    Verb.FILE: "summary",
    Verb.INTEGRATION: "summary",
    **{v: "text" for v in TEXT_VERBS},
}
BELOW: Final = {"text": "(text below)", "item": "(item below)", "app": "(app name below)",
                "summary": "(details below)"}  # fmt: skip
FILE_OPS: Final = {"stat": "check", "list": "list", "reveal": "reveal", "open": "open",
                   "new_folder": "new folder",
                   "move": "move", "rename": "rename", "zip": "zip", "trash": "trash",
                   "screenshot": "screenshot"}  # fmt: skip
FILE_COUNT_MAX = 100
INTEGRATION_LINES: Final = frozenset({"calendar stat", "calendar list", "calendar create", "calendar move",
                                      "calendar delete", "reminders list", "reminders create",
                                      "reminders complete", "contacts resolve"})  # fmt: skip

Arg = tuple[str, str | int]


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionLine:
    verb: Verb
    ref: str | None  # an element ref; for scroll, None means the window
    args: tuple[Arg, ...]  # closed-vocabulary args only, in the verb's fixed order
    free_text: str | None  # the name of the arg shown below, in the untrusted block; never its value

    def render(self) -> str:
        """The canonical one-line form, e.g. `keys cmd+backspace`, `put e7 at end (typed text below)`."""
        parts = ["bring", "forward"] if self.verb is Verb.BRING_FORWARD else [self.verb.value]
        if self.verb is Verb.SCROLL:
            parts.append(self.ref if self.ref is not None else "window")
        elif self.ref is not None:
            parts.append(self.ref)
        for key, value in self.args:
            if self.verb is Verb.PUT and key == "at":
                parts += ["replace"] if value == "replace" else ["at", str(value)]
            else:
                parts.append(str(value))
        if self.free_text is not None:
            parts.append("(typed text below)" if self.verb is Verb.PUT else BELOW[self.free_text])
        line = " ".join(parts)
        if not LINE.fullmatch(line):
            raise ValueError("the action line is not a plain one-line rendering")
        return line


@dataclass(frozen=True, slots=True)
class Why:
    rule_id: str
    text: str | None  # from the WHY table; None when the id has no entry


def _str(args: Mapping[str, str | int], key: str) -> str:
    value = args[key]
    if type(value) is not str:
        raise ValueError(f"{key} must be text")
    return value


def _int(args: Mapping[str, str | int], key: str, low: int, high: int) -> int:
    value = args[key]
    if type(value) is not int or not low <= value <= high:  # bool is refused: type() is exact
        raise ValueError(f"{key} must be a whole number from {low} to {high}")
    return value


def _check_target(action: Action) -> None:
    verb, ref = action.verb, action.target
    if verb in NEEDS_REF and ref is None:
        raise ValueError(f"{verb.value} needs an element ref")
    if verb not in NEEDS_REF and verb is not Verb.SCROLL and ref is not None:
        raise ValueError(f"{verb.value} takes no element ref")
    if ref is not None and not REF.fullmatch(ref):
        raise ValueError("bad element ref")


def _closed_args(action: Action) -> tuple[Arg, ...]:
    a, verb = action.args, action.verb
    if verb is Verb.PUT:
        at = _str(a, "at")
        if at not in AT:
            raise ValueError("put position must be end, start, selection or replace")
        _str(a, "text")
        return (("at", at),)
    if verb is Verb.KEYS:
        combo = _str(a, "combo")
        if not COMBO.fullmatch(combo):
            raise ValueError("key combo must look like cmd+shift+n (lowercase)")
        return (("combo", combo),)
    if verb is Verb.SCROLL:
        direction = _str(a, "direction")
        if direction not in DIRECTIONS:
            raise ValueError("direction must be up, down, left or right")
        return (("direction", direction), ("amount", _int(a, "amount", 1, SCROLL_MAX)))
    if verb is Verb.WAIT:
        return (("ms", _int(a, "ms", 0, WAIT_MAX_MS)),)
    if verb is Verb.FILE:
        op = _str(a, "op")
        if op not in FILE_OPS:
            raise ValueError("unknown file operation")
        _str(a, "summary")
        return (("op", FILE_OPS[op]), ("count", _int(a, "count", 0, FILE_COUNT_MAX)))
    if verb is Verb.INTEGRATION:
        line = f"{_str(a, 'capability')} {_str(a, 'op')}"
        if line not in INTEGRATION_LINES:
            raise ValueError("unknown integration operation")
        _str(a, "summary")
        return (("op", line),)
    if verb in FREE_TEXT:
        _str(a, FREE_TEXT[verb])
    return ()


CU_KEYS: Final = frozenset({"cu", "x", "y", "x2", "y2"})  # vision-core: a step's member and shot point


def _cu_keys(action: Action) -> frozenset[str]:
    """vision-core: a computer-use step's own keys (the member and its shot coordinates; never shown)."""
    cu = action.args.get("cu")
    if type(cu) is not str or not re.fullmatch(r"[a-z_]{1,24}", cu):
        return frozenset()
    return CU_KEYS & frozenset(action.args)


def action_line(action: Action) -> ActionLine:
    """The trusted line for `action`; ValueError when its shape is not one the card can show."""
    if type(action) is not Action:
        raise TypeError("action_line takes an Action")
    verb = action.verb
    if verb not in KEYS:
        raise ValueError(f"no action line for {verb.value}")
    _check_target(action)
    if frozenset(action.args.keys()) - _cu_keys(action) != KEYS[verb]:
        raise ValueError(f"{verb.value} takes exactly the args: {', '.join(sorted(KEYS[verb])) or 'none'}")
    line = ActionLine(verb=verb, ref=action.target, args=_closed_args(action), free_text=FREE_TEXT.get(verb))
    line.render()  # the backstop runs at build time too
    return line


def free_text(action: Action) -> str:
    """The value the card shows in its untrusted text block: what would be typed, picked or launched."""
    key = FREE_TEXT.get(action.verb)
    if key is None:
        return ""
    value = action.args.get(key, "")
    return value if type(value) is str else ""


def why_for(rule_ids: tuple[str, ...]) -> tuple[Why, ...]:
    """One Why per distinct rule id, in order; the text only from the fixed WHY table."""
    if not all(type(r) is str and RULE_ID.fullmatch(r) for r in rule_ids):
        raise ValueError("rule ids must look like confirm.send")
    return tuple(Why(r, WHY.get(r)) for r in dict.fromkeys(rule_ids))
