"""The shown-view resolver (F030 Rev 2 items 1 and 3): what the gate and the dispatcher may know about refs.

One per session, built empty at start (the GateContext that holds it is pre-built) and loaded once per turn
with that turn's element table and `PlannerPrompt.shown_refs`. Only rows the model was shown exist here:
`resolve()` returns None for a trimmed row (hard-deny then denies it), `fingerprint()` raises for it, and
`knows()` is False, so `Session.submit` refuses it before the gate. The full table is the client's business
(refs and fingerprints on its side); this view never widens it.

Stale focus, the simplest version that is safe (F040 security review, Rev 2 item 3 and Rev 2.1): after any
action in a turn that can move the focus, `focused()` returns None for the rest of the turn, so hard-deny
lets only its NON_EDITING keys through and, with Sends off, the label stage denies space or return.
Focus-moving means: a key combo with tab, any arrow key, page up/down, home, end or escape, or one that
doesn't parse (fail closed; cmd+` lands here); and any tap, put, pick or launch (each can move focus too,
so this is stricter than Rev 2 item 3). The mark is set whatever the gate decided: in Rehearsal nothing
runs, but the plan shows what Live would do.
"""

from dataclasses import dataclass

from hc.core.action import Action, Verb
from hc.observe.table import ElementTable, Row
from hc.safety.intent import TargetInfo, normalise_combo

FOCUS_KEYS = frozenset({"tab", "up", "down", "left", "right", "pageup", "pagedown", "home", "end", "escape"})
MOVES_FOCUS = frozenset({Verb.TAP, Verb.PUT, Verb.PICK, Verb.LAUNCH})


@dataclass(frozen=True, slots=True)
class _View:
    gen: int
    rows: dict[str, Row]


def moves_focus(action: Action) -> bool:
    if action.verb in MOVES_FOCUS:
        return True
    if action.verb is not Verb.KEYS:
        return False
    combo = action.args.get("combo")
    keys = normalise_combo(combo) if isinstance(combo, str) else None
    return keys is None or not keys.isdisjoint(FOCUS_KEYS)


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
        """Called once per submitted action, after the gate: marks the focus stale if it may have moved."""
        if moves_focus(action):
            self._stale = True

    @property
    def focus_stale(self) -> bool:
        return self._stale
