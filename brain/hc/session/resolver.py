"""The shown-view resolver (F030 Rev 2 items 1 and 3): what the gate and the dispatcher may know about refs.

One per session, built empty at start (the GateContext that holds it is pre-built) and loaded once per turn
with that turn's element table and `PlannerPrompt.shown_refs`. Only rows the model was shown exist here:
`resolve()` returns None for a trimmed row (hard-deny then denies it), `fingerprint()` raises for it, and
`knows()` is False, so `Session.submit` refuses it before the gate. The full table is the client's business
(refs and fingerprints on its side); this view never widens it.

Stale focus, fail closed (F040 security review, Rev 2 item 3, Rev 2.1, F030 security review MEDIUM): after
every app-touching action in a turn, `focused()` returns None for the rest of the turn, so hard-deny lets
only its NON_EDITING keys through and, with Sends off, the label stage denies space or return. Any key can
move focus (space or return on a button, cmd+l, cmd+f, cmd+n, single-letter app shortcuts), and so can
tap, put, pick and launch. The only actions that keep it: `scroll`, `look`, `find`, the exempt verbs that
touch no app (say, ask, done, fail, wait), and one plain printable character (a letter or digit, no
modifier) typed while the focus is still fresh and is an editable, non-secure field. The mark is set
whatever the gate decided: in Rehearsal nothing runs, but the plan shows what Live would do.
"""

from dataclasses import dataclass

from hc.core.action import Action, Verb
from hc.observe.table import ElementTable, Row
from hc.safety.hard_deny import EXEMPT
from hc.safety.intent import EDITABLE_ROLES, TargetInfo, is_secure, normalise_combo

KEEPS_FOCUS = frozenset({Verb.SCROLL, Verb.LOOK, Verb.FIND}) | EXEMPT


@dataclass(frozen=True, slots=True)
class _View:
    gen: int
    rows: dict[str, Row]


def _one_character(action: Action) -> bool:
    """`keys x`: one letter or digit with no modifier (what typing a character into a field sends)."""
    combo = action.args.get("combo")
    keys = normalise_combo(combo) if isinstance(combo, str) else None
    return keys is not None and len(keys) == 1 and all(len(k) == 1 for k in keys)


def _info(row: Row) -> TargetInfo:
    secure = row.secure or row.role == "AXSecureTextField"
    value = None if secure else row.value
    return TargetInfo(role=row.role, label=row.label, value=value, near=row.near, secure=secure)


class ShownResolver:
    """resolve / focused / table_gen / fingerprint over the rows the model was shown in this turn."""

    def __init__(self) -> None:
        self._view: _View | None = None
        self._stale = False

    def load(self, table: ElementTable, shown_refs: frozenset[str]) -> None:
        """A new turn's view: only rows whose ref is in `shown_refs`. Clears the stale-focus mark."""
        if type(table) is not ElementTable or type(shown_refs) is not frozenset:
            raise TypeError("load() needs an ElementTable and the prompt's shown refs")
        rows = {row.ref: row for row in table.rows if row.ref in shown_refs}
        self._view = _View(table.gen, rows)
        self._stale = False

    def clear(self) -> None:
        self._view, self._stale = None, False

    def knows(self, ref: str) -> bool:
        return self._view is not None and ref in self._view.rows

    def resolve(self, ref: str) -> TargetInfo | None:
        if self._view is None or ref not in self._view.rows:
            return None
        return _info(self._view.rows[ref])

    def focused(self) -> TargetInfo | None:
        if self._view is None or self._stale:
            return None
        rows = [row for row in self._view.rows.values() if "focused" in row.flags]
        return _info(rows[0]) if len(rows) == 1 else None  # none or several: unknown

    def table_gen(self) -> int:
        if self._view is None:
            raise LookupError("no table loaded")
        return self._view.gen

    def fingerprint(self, ref: str) -> str:
        if self._view is None or ref not in self._view.rows:
            raise KeyError("unknown ref")  # the ref itself is never echoed
        return self._view.rows[ref].fingerprint

    def after(self, action: Action) -> None:
        """Called once per submitted action, after the gate: marks the focus stale unless it surely stayed."""
        if not self._keeps_focus(action):
            self._stale = True

    def _keeps_focus(self, action: Action) -> bool:
        if action.verb in KEEPS_FOCUS:
            return True
        if action.verb is not Verb.KEYS or not _one_character(action):
            return False
        field = self.focused()  # None when already stale, unknown or ambiguous
        return field is not None and field.role in EDITABLE_ROLES and not is_secure(field)

    @property
    def focus_stale(self) -> bool:
        return self._stale
