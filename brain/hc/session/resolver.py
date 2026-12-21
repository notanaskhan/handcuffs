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
tap, put, pick and launch, and `wait` (the app may change while the agent waits). The only actions that
keep it: `scroll`, `look`, `find` and the exempt verbs that touch no app and wait for nobody (say, done,
fail); `ask` waits for the user's answer (F179 (c)), so it marks focus stale too. So at
most ONE keystroke per observation is judged with a known focus (a plain character typed into the focused
field included): longer text must use `put <ref>`, which names and re-checks its target (F030 security
re-check). The mark is set whatever the gate decided: in Rehearsal nothing runs, but the plan shows
what Live would do.
"""

from dataclasses import dataclass

from hc.core.action import Action, Verb
from hc.observe.table import ElementTable, Row
from hc.safety.grant import NONE, has_cue
from hc.safety.hard_deny import EXEMPT
from hc.safety.intent import TargetInfo

# F179 (c): `ask` waits for the user's answer, so it no longer keeps focus (nor does `wait`).
KEEPS_FOCUS = frozenset({Verb.SCROLL, Verb.LOOK, Verb.FIND}) | (EXEMPT - {Verb.WAIT, Verb.ASK})


@dataclass(frozen=True, slots=True)
class _View:
    gen: int
    rows: dict[str, Row]
    consent: bool  # a consent cue anywhere in the table (trimmed rows included)
    modal: bool  # any row of the table in a sheet, dialog or popover, or with an unknown container


def _secure(row: Row) -> bool:
    return row.secure or row.role == "AXSecureTextField"


def _context(row: Row, consent: bool) -> str | None:
    """F137: the row's container; only a "none" row on a page with a consent cue becomes "consent"."""
    if row.container == NONE:
        return "consent" if consent else NONE
    return row.container  # sheet, dialog, popover, None or anything unexpected: modal, never overridden


def _info(row: Row, consent: bool) -> TargetInfo:
    secure = _secure(row)
    value = None if secure else row.value
    return TargetInfo(role=row.role, label=row.label, value=value, near=row.near, secure=secure,
                      context=_context(row, consent), subrole=row.subrole, in_web=row.in_web,
                      window_default_button=row.window_default_button)  # fmt: skip


def _cue(rows: tuple[Row, ...]) -> bool:
    return any(not _secure(r) and any(has_cue(t) for t in (r.label, r.value, r.near) if t) for r in rows)


class ShownResolver:
    """resolve / focused / table_gen / fingerprint over the rows the model was shown in this turn."""

    def __init__(self) -> None:
        self._view: _View | None = None
        self._stale = False
        self._put_focus: tuple[str, str] | None = None  # ADR 0056: (action id, fingerprint), one put only

    def load(self, table: ElementTable, shown_refs: frozenset[str]) -> None:
        """A new turn's view: only rows whose ref is in `shown_refs`. Clears the stale-focus mark."""
        if type(table) is not ElementTable or type(shown_refs) is not frozenset:
            raise TypeError("load() needs an ElementTable and the prompt's shown refs")
        rows = {row.ref: row for row in table.rows if row.ref in shown_refs}
        consent = _cue(table.rows)  # over the whole table, before the shown-refs filter (F137 Rev 2 item 11)
        modal = any(row.container != NONE for row in table.rows)
        self._view = _View(table.gen, rows, consent, modal)
        self._stale = False
        self._put_focus = None

    def clear(self) -> None:
        self._view, self._stale, self._put_focus = None, False, None

    def knows(self, ref: str) -> bool:
        return self._view is not None and ref in self._view.rows

    def resolve(self, ref: str) -> TargetInfo | None:
        if self._view is None or ref not in self._view.rows:
            return None
        return _info(self._view.rows[ref], self._view.consent)

    def focused(self) -> TargetInfo | None:
        if self._view is None or self._stale:
            return None
        rows = [row for row in self._view.rows.values() if "focused" in row.flags]
        return _info(rows[0], self._view.consent) if len(rows) == 1 else None  # none or several: unknown

    def focused_fingerprint(self) -> str | None:
        """F179 (c): the fingerprint of the one focused shown row **as observed** (the stale mark doesn't
        apply: the wait barrier compares the observation's focus with a fresh one); None for none or several.
        Never used by the gate, whose focus view is `focused()`."""
        if self._view is None:
            return None
        rows = [row for row in self._view.rows.values() if "focused" in row.flags]
        return rows[0].fingerprint if len(rows) == 1 else None

    def frame(self, ref: str) -> tuple[int, int, int, int] | None:
        """F069: the shown row's frame as observed, for the character cursor only (never a gate input)."""
        if self._view is None or ref not in self._view.rows:
            return None
        return self._view.rows[ref].frame

    def focused_frame(self) -> tuple[int, int, int, int] | None:
        """F069: the frame of the one focused shown row as observed (as `focused_fingerprint`); the cursor's
        target for an act at focus. None for none or several."""
        if self._view is None:
            return None
        rows = [row for row in self._view.rows.values() if "focused" in row.flags]
        return rows[0].frame if len(rows) == 1 else None

    def knows_any(self) -> bool:
        return self._view is not None

    def grant_view(self) -> bool:
        """F137: whether the table shows a modal or consent row (Return may press a sheet's default button).
        True when nothing is loaded (fail closed)."""
        return self._view is None or self._view.modal or self._view.consent

    def selected(self, ref: str) -> bool | None:
        """F061: whether the shown row is selected as observed this turn; None for an unknown ref."""
        if self._view is None or ref not in self._view.rows:
            return None
        return "selected" in self._view.rows[ref].flags

    def table_gen(self) -> int:
        if self._view is None:
            raise LookupError("no table loaded")
        return self._view.gen

    def fingerprint(self, ref: str) -> str:
        if self._view is None or ref not in self._view.rows:
            raise KeyError("unknown ref")  # the ref itself is never echoed
        return self._view.rows[ref].fingerprint

    def after(self, action: Action) -> None:
        """Called once per submitted action, after the gate: marks the focus stale unless it surely stayed.
        Ends any put-focus re-bind (ADR 0056)."""
        self._put_focus = None
        if action.verb not in KEEPS_FOCUS:
            self._stale = True

    def rebind_put_focus(self, action: Action, fingerprint: str) -> None:
        """ADR 0056: the put's step check saw, in a fresh observation, exactly one focused element and it was
        the put's judged target. Only for this put's ticket: `focused()` (the gate's focus view) stays as it
        is, and `after()` ends it. Anything but a put is ignored."""
        if action.verb is Verb.PUT and type(fingerprint) is str:
            self._put_focus = (str(action.id), fingerprint)

    def put_focus(self, action: Action) -> str | None:
        """ADR 0056: the re-bound focus for exactly this put, only when it is the put's shown target's
        fingerprint; else None (the ticket then carries no judged focus and the client refuses the insert)."""
        bound = self._put_focus
        if bound is None or action.verb is not Verb.PUT or bound[0] != str(action.id):
            return None
        if self._view is None or action.target is None or action.target not in self._view.rows:
            return None
        return bound[1] if self._view.rows[action.target].fingerprint == bound[1] else None

    @property
    def focus_stale(self) -> bool:
        return self._stale
