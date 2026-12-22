"""Type into what has focus (interact, human 2026-12-22): `put focus "<text>"`.

Many fields only exist after a click or a shortcut (a search box that opens from a Search button or cmd+f, a
chat input, a rename field, a dialog's text box) and are not in the turn's table, or no longer are. For a
`put` with no target (the parser's `put focus`), `bind` takes one read-only step observe right before the
gate and picks the one focused element of that fresh look. It is adopted (ShownResolver.adopt_focus) under a
ref no shown row uses, and the put goes on as a put to that ref: the same gate, step check, ticket and
client checks as any put (the client finds it by fingerprint in its own walk and types through its usual
set / insert / keystroke paths).

Fails closed: the fresh look must be the turn's app and process, reachable and newer, with exactly one focused
element, unique by fingerprint, whose role is an editable text role (intent.EDITABLE_ROLES, the client's
text roles) and which is not secure by flag, role or subrole. Anything else is refused before the gate with
`deny.no_focus` (nothing typed); the run then re-plans from a fresh look (step_end.refused_step).
"""

from dataclasses import replace
from typing import TYPE_CHECKING

from hc.act.dispatcher import Dispatched
from hc.core.action import Action, Verb
from hc.observe.table import ElementTable, Row
from hc.safety.focus_moved import NO_FOCUS
from hc.safety.intent import EDITABLE_ROLES
from hc.session.resolver import secure_row, table_flags
from hc.wire.observe import ObservationBody

if TYPE_CHECKING:
    from hc.session.session import Session

NO_FOCUS_WHY = "no editable focus to type into"


def wants(action: object) -> bool:
    """A `put` with no target: the parser's `put focus "<text>"`."""
    return isinstance(action, Action) and action.verb is Verb.PUT and action.target is None


def pick(body: object, *, bundle: str, pid: int | None, gen: int | None) -> tuple[Row, bool, bool] | None:
    """(the one focused editable row, the fresh table's modal, consent), or None (see the module doc)."""
    if (
        type(body) is not ObservationBody
        or body.reach != "ok"
        or type(pid) is not int
        or type(gen) is not int
    ):
        return None
    if body.app.bundle_id != bundle or body.app.pid != pid or body.gen <= gen:
        return None
    rows = ElementTable.from_observation(body).rows
    focused = [r for r in rows if "focused" in r.flags]
    if len(focused) != 1:
        return None
    row = focused[0]
    if not row.fingerprint or sum(r.fingerprint == row.fingerprint for r in rows) != 1:
        return None
    if secure_row(row) or row.role not in EDITABLE_ROLES:
        return None
    modal, consent = table_flags(rows)
    return row, modal, consent


async def bind(session: Session, action: Action) -> Dispatched:
    """Submit the put rewritten to the adopted ref (through `Session.submit`, the one path to the gate), or
    refuse it (`deny.no_focus`, or the stop refusal). Waits for a held confirmation like any submit."""
    await session._unheld.wait()
    if session.stopped:
        return session._refuse_stopped(action)
    observe = session.steps.observe
    body = None
    if observe is not None:
        try:
            body = await observe(action.id)
        except Exception:
            body = None
    if session.stopped:
        return session._refuse_stopped(action)
    try:
        gen: int | None = session.resolver.table_gen()
    except LookupError:
        gen = None
    got = pick(body, bundle=session.target.bundle_id, pid=session.turn_pid, gen=gen)
    ref = None
    if got is not None:
        row, modal, consent = got
        ref = session.resolver.adopt_focus(action, row, modal=modal, consent=consent)
    if ref is None:
        session.replan = NO_FOCUS
        return session._refuse(action, NO_FOCUS, NO_FOCUS_WHY)
    try:
        return await session.submit(replace(action, target=ref))
    finally:
        session.resolver.end_adopted()  # security pass LOW: however that put ended, no later line may name it
