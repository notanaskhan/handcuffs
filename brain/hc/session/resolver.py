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
Two exceptions, each for one action id and each ended by `after()`: a put's ticket focus (ADR 0056), and a
`keys` Return or shortcut judged on the one focused row of a fresh observation taken right before it
(F194, ADR 0062: `rebind_keys_focus`; every gate stage reads it through `focused()`). That keystroke still
has its own observation.
A third (interact): `put focus "<text>"` adopts the one focused, editable, non-secure row of a fresh look
(`adopt_focus`, hc.session.focus_put) under a ref no shown row uses. `knows()` accepts it only until `after()`
of that put; the row stays readable (resolve, fingerprint, frame) for that put's delivery until the next load.
"""

from dataclasses import dataclass, replace

from hc.core.action import Action, Verb
from hc.observe.table import ElementTable, Row
from hc.safety.grant import NONE, has_cue
from hc.safety.hard_deny import EXEMPT
from hc.safety.intent import TargetInfo

SECURE_ROLE = "AXSecureTextField"
MODAL_CONTAINERS = frozenset({"sheet", "dialog", "popover"})
# F179 (c): `ask` waits for the user's answer, so it no longer keeps focus (nor does `wait`).
KEEPS_FOCUS = frozenset({Verb.SCROLL, Verb.LOOK, Verb.FIND}) | (EXEMPT - {Verb.WAIT, Verb.ASK})


@dataclass(frozen=True, slots=True)
class _View:
    gen: int
    rows: dict[str, Row]
    consent: bool  # a consent cue anywhere in the table (trimmed rows included)
    modal: bool  # any row of the table in a sheet, dialog or popover, or with an unknown container
    title: str | None = None  # return-smart: the window title, untrusted, only for the return.v1 question


def _secure(row: Row) -> bool:
    return row.secure or row.role == SECURE_ROLE


def secure_row(row: Row) -> bool:
    """interact (focus_put): secure unless the flag says exactly False and neither role nor subrole is
    AXSecureTextField (fails closed)."""
    return row.secure is not False or SECURE_ROLE in (row.role, row.subrole)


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
                      window_default_button=row.window_default_button, in_search=row.in_search,
                      in_toolbar=row.in_toolbar, autocomplete=row.autocomplete)  # fmt: skip


def _cue(rows: tuple[Row, ...]) -> bool:
    return any(not _secure(r) and any(has_cue(t) for t in (r.label, r.value, r.near) if t) for r in rows)


def table_flags(rows: tuple[Row, ...]) -> tuple[bool, bool]:
    """(modal, consent) over a whole table: any row in a sheet, dialog or popover (music-fixes, human
    2026-12-22: an unknown container is a normal window); a consent cue anywhere (F137)."""
    return any(row.container in MODAL_CONTAINERS for row in rows), _cue(rows)


def merge_looks(shown: Row, fresh: Row) -> Row | None:
    """F194 (Rev 1 item 4): the focused row as both looks see it, under the shown ref; None unless they agree
    on role, subrole, in_web and container. Label, value and near are the fresh look's; the rest fails
    closed: modal if either container isn't "none", the window's default button unless both say False,
    secure if either secure flag or either role or subrole is AXSecureTextField."""
    if (fresh.role, fresh.subrole, fresh.in_web, fresh.container) != (shown.role, shown.subrole, shown.in_web,
                                                                       shown.container):  # fmt: skip
        return None
    if _facts(fresh) != _facts(shown):  # return-smart: the Return-structure facts must agree too
        return None
    container = fresh.container if fresh.container != NONE else shown.container
    default = fresh.window_default_button is not False or shown.window_default_button is not False
    secure = any(r.secure is not False or SECURE_ROLE in (r.role, r.subrole) for r in (fresh, shown))
    return replace(fresh, ref=shown.ref, secure=secure, container=container, window_default_button=default)


def _facts(row: Row) -> tuple[bool | None, bool | None, bool | None]:
    return row.in_search, row.in_toolbar, row.autocomplete


ADOPTED_BASE = 900000  # interact: adopted focus refs are e900000 and up (never a shown ref)


@dataclass(slots=True)
class _Adopted:
    action: str
    row: Row
    modal: bool
    consent: bool
    active: bool = True


@dataclass(frozen=True, slots=True)
class _KeysFocus:
    agent: str
    action: str
    row: Row
    modal: bool
    consent: bool


class ShownResolver:
    """resolve / focused / table_gen / fingerprint over the rows the model was shown in this turn."""

    def __init__(self) -> None:
        self._view: _View | None = None
        self._stale = False
        self._put_focus: tuple[str, str] | None = None  # ADR 0056: (action id, fingerprint), one put only
        self._keys_focus: _KeysFocus | None = None  # F194: one keys action's fresh focus
        self._adopted: _Adopted | None = None  # interact: one `put focus` action's fresh focused row

    def load(self, table: ElementTable, shown_refs: frozenset[str]) -> None:
        """A new turn's view: only rows whose ref is in `shown_refs`. Clears the stale-focus mark."""
        if type(table) is not ElementTable or type(shown_refs) is not frozenset:
            raise TypeError("load() needs an ElementTable and the prompt's shown refs")
        rows = {row.ref: row for row in table.rows if row.ref in shown_refs}
        modal, consent = table_flags(table.rows)  # the whole table, before the shown filter (F137 Rev 2 #11)
        self._view = _View(table.gen, rows, consent, modal, table.window_title)
        self._stale = False
        self._put_focus = self._keys_focus = self._adopted = None

    def clear(self) -> None:
        self._view, self._stale, self._put_focus, self._keys_focus = None, False, None, None
        self._adopted = None

    def _row(self, ref: str) -> Row | None:
        """A shown row, or the adopted focus row (interact) by its own ref."""
        if self._view is None:
            return None
        row = self._view.rows.get(ref)
        adopted = self._adopted
        if row is None and adopted is not None and adopted.row.ref == ref:
            return adopted.row
        return row

    def knows(self, ref: str) -> bool:
        if self._view is None:
            return False
        adopted = self._adopted
        return ref in self._view.rows or (adopted is not None and adopted.active and adopted.row.ref == ref)

    def resolve(self, ref: str) -> TargetInfo | None:
        row = self._row(ref)
        if self._view is None or row is None:
            return None
        adopted = self._adopted
        consent = self._view.consent or (adopted is not None and adopted.row is row and adopted.consent)
        return _info(row, consent)

    def focused(self) -> TargetInfo | None:
        bound = self._keys_focus
        if self._view is not None and bound is not None:  # F194: the fresh focus, for one keys action
            return _info(bound.row, self._view.consent or bound.consent)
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
        adopted = self._adopted
        if adopted is not None and adopted.active:  # interact: the focus the put was judged on, just read
            return adopted.row.fingerprint
        rows = [row for row in self._view.rows.values() if "focused" in row.flags]
        return rows[0].fingerprint if len(rows) == 1 else None

    def frame(self, ref: str) -> tuple[int, int, int, int] | None:
        """F069: the shown row's frame as observed, for the character cursor only (never a gate input)."""
        row = self._row(ref)
        return None if row is None else row.frame

    def focused_frame(self) -> tuple[int, int, int, int] | None:
        """F069: the frame of the one focused shown row as observed (as `focused_fingerprint`); the cursor's
        target for an act at focus. None for none or several."""
        if self._view is None:
            return None
        rows = [row for row in self._view.rows.values() if "focused" in row.flags]
        return rows[0].frame if len(rows) == 1 else None

    def window_title(self) -> str | None:
        """return-smart: the table's window title (untrusted screen text, for the return.v1 question only)."""
        return None if self._view is None else self._view.title

    def knows_any(self) -> bool:
        return self._view is not None

    def grant_view(self) -> bool:
        """F137: whether the table shows a modal or consent row (Return may press a sheet's default button).
        True when nothing is loaded (fail closed)."""
        bound, adopted = self._keys_focus, self._adopted
        fresh = bound is not None and (bound.modal or bound.consent)  # F194: the fresh table's flags too
        fresh = fresh or (adopted is not None and adopted.active and (adopted.modal or adopted.consent))
        return self._view is None or self._view.modal or self._view.consent or fresh

    def shown_rows(self) -> tuple[Row, ...]:
        """F194: the rows the model was shown this turn (fresh_focus.pick matches the fresh focus to one)."""
        if self._view is None:
            return ()
        adopted = self._adopted  # interact: a box typed into by `put focus` is one the model was told about
        return (*self._view.rows.values(), *((adopted.row,) if adopted is not None else ()))

    def selected(self, ref: str) -> bool | None:
        """F061: whether the shown row is selected as observed this turn; None for an unknown ref."""
        row = self._row(ref)
        return None if row is None else "selected" in row.flags

    def table_gen(self) -> int:
        if self._view is None:
            raise LookupError("no table loaded")
        return self._view.gen

    def fingerprint(self, ref: str) -> str:
        row = self._row(ref)
        if row is None:
            raise KeyError("unknown ref")  # the ref itself is never echoed
        return row.fingerprint

    def after(self, action: Action) -> None:
        """Called once per submitted action, after the gate: marks the focus stale unless it surely stayed.
        Ends any put-focus (ADR 0056) or keys-focus (F194) re-bind."""
        self._put_focus = self._keys_focus = None
        if self._adopted is not None:
            self._adopted.active = False  # interact: only its own put may name the adopted ref
        if action.verb not in KEEPS_FOCUS:
            self._stale = True

    def end_adopted(self) -> None:
        """interact: the adopted ref may no longer be named (its row stays readable until the next load)."""
        if self._adopted is not None:
            self._adopted.active = False

    def adopt_focus(self, action: Action, row: Row, *, modal: bool, consent: bool) -> str | None:
        """interact: `row` (the one focused, editable, non-secure row of a fresh look, picked by
        hc.session.focus_put) under a new ref no shown row has; returns that ref, or None (nothing loaded, not
        a put). `modal` and `consent` are the fresh table's (they only ever make the gate stricter)."""
        if self._view is None or not isinstance(action, Action) or action.verb is not Verb.PUT:
            return None
        if type(row) is not Row:
            return None
        n = ADOPTED_BASE
        while f"e{n}" in self._view.rows:
            n += 1
        ref = f"e{n}"
        self._adopted = _Adopted(
            str(action.id), replace(row, ref=ref), modal is not False, consent is not False
        )
        return ref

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
        row = self._row(action.target) if action.target is not None else None
        return bound[1] if row is not None and row.fingerprint == bound[1] else None

    def rebind_keys_focus(self, action: Action, row: Row | None, *, modal: bool, consent: bool) -> None:
        """F194 (ADR 0062): `focused()` is `row` (the one focused row of a fresh observation, picked by
        hc.session.fresh_focus) until `after()`, for this keys action only. Anything but keys, or no row,
        stores nothing (the focus stays unknown). `modal` and `consent` are the fresh table's."""
        if isinstance(action, Action) and action.verb is Verb.KEYS and type(row) is Row:
            self._keys_focus = _KeysFocus(str(action.agent.id), str(action.id), row, modal is not False,
                                          consent is not False)  # fmt: skip

    def end_keys_focus(self) -> None:
        self._keys_focus = None

    def keys_focus(self, action: Action) -> str | None:
        """F194: the re-bound fingerprint for exactly this agent's keys action (the ticket's reader)."""
        bound = self._keys_focus
        if bound is None or not isinstance(action, Action) or action.verb is not Verb.KEYS:
            return None
        return bound.row.fingerprint if (bound.agent, bound.action) == (str(action.agent.id),
                                                                        str(action.id)) else None  # fmt: skip

    @property
    def focus_stale(self) -> bool:
        return self._stale
