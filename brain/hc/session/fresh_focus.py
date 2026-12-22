"""Keys judged against a fresh focus (F194, ADR 0062): which keys may be re-bound and the one focused row.

After an app-touching action the turn's focus is stale (`ShownResolver.after`). For ONE `keys` action, a
plain Return/Enter or a cmd/ctrl shortcut chord, the gate may judge the focus of a fresh observation taken
right before it (armed Live: the step check's own; Rehearsal and unarmed Live: one read-only step observe).
Typing keys, space and delete never re-bind: they stay judged with an unknown focus (one keystroke per
observation, F030). The focus is never taken from an earlier action's target (F186 R2-9).

`pick` is the one place a focused element is picked out of an observation for the gate
(tests/guardrails/test_keys_fresh_focus_static.py). It fails closed: anything unusual is None (unknown).
"""

from typing import TYPE_CHECKING

from hc.core.action import Action, Verb
from hc.observe.table import ElementTable, Row
from hc.safety.intent import MODIFIERS, normalise_combo
from hc.safety.search_return import plain_return
from hc.session.resolver import ADOPTED_BASE, merge_looks, table_flags
from hc.wire.observe import ObservationBody

if TYPE_CHECKING:
    from hc.session.session import Session

_SHORTCUT_MODS = frozenset({"cmd", "ctrl"})
_NEVER_MAIN = frozenset({"delete", "forwarddelete", "space"})  # edits or presses: stays stale (Rev 1 item 2)
# Paste, cut and undo edit text the gate never sees (security review LOW-1): stays stale with any modifier.
_EDIT_CHORD_MAIN = frozenset({"v", "x", "z"})


def rebinds(action: object) -> bool:
    """A `keys` action whose combo is a plain Return/Enter, or a chord holding cmd or ctrl whose one main key
    is not delete, forward-delete, space, or the paste/cut/undo letters v, x, z."""
    if not isinstance(action, Action) or action.verb is not Verb.KEYS:
        return False
    combo = action.args.get("combo")
    if type(combo) is not str:
        return False
    if plain_return(combo):
        return True
    keys = normalise_combo(combo) if len(combo) <= 200 else None
    if keys is None:
        return False
    main = keys - MODIFIERS
    return bool(keys & _SHORTCUT_MODS) and len(main) == 1 and not main & (_NEVER_MAIN | _EDIT_CHORD_MAIN)


def pick(body: object, *, bundle: str, pid: int | None, gen: int, shown: tuple[Row, ...]) -> Row | None:
    """The one focused element of a fresh observation, as a Row under its shown ref; None (unknown) unless
    the body is the turn's app and process, reachable and newer, exactly one element is focused, its
    fingerprint is unique in the body and matches exactly one shown row, and both looks agree
    (resolver.merge_looks: role, subrole, in_web, container; the rest combined fail-closed)."""
    if type(body) is not ObservationBody or body.reach != "ok" or type(pid) is not int:
        return None
    if body.app.bundle_id != bundle or body.app.pid != pid or type(gen) is not int or body.gen <= gen:
        return None
    rows = ElementTable.from_observation(body).rows
    focused = [r for r in rows if "focused" in r.flags]
    if len(focused) != 1:
        return None
    fresh = focused[0]
    if sum(r.fingerprint == fresh.fingerprint for r in rows) != 1:
        return None
    matched = [r for r in shown if r.fingerprint == fresh.fingerprint]
    if len(matched) > 1:  # web-act (live 00:56: Return after a put focus denied): a `put focus` adopted the
        matched = [r for r in matched if not _adopted_ref(r.ref)]  # shown row itself; that is one element
    return merge_looks(matched[0], fresh) if len(matched) == 1 else None


def _adopted_ref(ref: str) -> bool:
    return ref[1:].isdigit() and int(ref[1:]) >= ADOPTED_BASE


def fresh_flags(body: ObservationBody) -> tuple[bool, bool]:
    """(modal, consent) of the whole fresh table (F137's grant view)."""
    return table_flags(ElementTable.from_observation(body).rows)


async def focus_observe(session: Session, action: Action) -> ObservationBody | None:
    """Rehearsal and unarmed Live: one read-only step observe through the run's observer, or None (not wired,
    no answer, an exception). No answer marks the turn quiet: no other focus observe this turn (Rev 1 item 6).
    Never raises, never refuses."""
    observe = session.steps.observe
    if observe is None or session.barrier.quiet:
        return None
    try:
        body = await observe(action.id)
    except Exception:
        body = None
    if body is None:
        session.barrier.quiet = True
    return body if type(body) is ObservationBody else None
