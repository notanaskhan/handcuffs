"""The Session's refusals before the gate (split out of session.py, the one path to the dispatcher).

`Session._refused_first`, `_before_step` and `_refuse_stopped` delegate here; `Session.submit` and
`submit_confirmed` still call them by those names, so the F179 barrier-order guardrail reads session.py as
before.
- `refused_first`: a stop, an unshown or unknown ref (F098), Private mode (F042); else None.
- `before_step`: F050/F051 + F179 (c): in armed Live, the fresh observe before the gate (step_check.py); F067:
  between lines (or after a wait) a structural change asks plan_stale, and stale refuses `deny.plan_stale`.
  F194 (ADR 0062), the last thing a passing `before_step` does: a stale-focus keys Return or shortcut of the
  session's own agent is judged on the one focused row of a fresh observation (armed Live: the step check's;
  Rehearsal and unarmed Live: one read-only step observe). Never on the confirmed path. This is the only
  caller of `rebind_keys_focus` (tests/guardrails/test_keys_fresh_focus_static.py).
Every refusal is the fixed denied line and record of hc.session.refusal (through `Session._refuse`).
"""

from collections.abc import Callable
from typing import TYPE_CHECKING

from hc.act.dispatcher import Dispatched
from hc.core.action import Action, Verb
from hc.core.clock import Clock
from hc.safety.focus_moved import FOCUS_NOT_NEEDED
from hc.safety.gate import Mode
from hc.safety.hard_deny import APP_TOUCHING, EXEMPT
from hc.safety.private_mode import PRIVATE
from hc.safety.stopped import STOPPED
from hc.session import fresh_focus, stale_lines
from hc.session import run_text as text
from hc.session.refocus import Judged
from hc.session.resolver import ADOPTED_BASE
from hc.session.step_check import needs_check
from hc.wire.observe import ObservationBody

if TYPE_CHECKING:
    from hc.session.session import Session

UNKNOWN_REF = "deny.unknown_ref"


def refused_first(session: Session, action: Action) -> Dispatched | None:
    if session.stopped:
        return refuse_stopped(session, action)
    if not known(session, action):
        return session._refuse(action, UNKNOWN_REF, "not in the shown table")
    if private_refusal(session, action):
        return session._refuse(action, PRIVATE, "private mode: one app only")
    return None


async def before_step(
    session: Session, action: Action, judged: Judged | None, *, armed: Callable[[], bool], clock: Clock
) -> Dispatched | None:
    """`armed` and `clock` come from the Session (the dispatcher's own chain, F048 check A)."""
    after_card = isinstance(action, Action) and session.barrier.confirming(action)
    _end_rebind(session)  # F194: nothing left over from another action (belt and braces)
    rebind = not after_card and _wants_fresh_focus(session, action)
    waited = session.barrier.waited
    if not (isinstance(action, Action) and needs_check(action, waited=waited, app_touching=APP_TOUCHING)
            and session.ctx.mode is Mode.LIVE and armed()):  # fmt: skip
        if rebind:  # Rehearsal / unarmed Live: one read-only look, never a refusal of its own
            body = await fresh_focus.focus_observe(session, action)
            if session.stopped:
                return refuse_stopped(session, action)
            _rebind_keys(session, action, body)
        return None
    got = await session.steps.run(judged, action, bundle=session.target.bundle_id, pid=session._turn_pid,
                                  waited=waited, clock=clock, timing=session._timing)  # fmt: skip
    if session.stopped:
        return refuse_stopped(session, action)
    if (
        got.rule is None and got.change is not None and not _adopted(action)
    ):  # F067: plan_stale, before the gate
        stale = await stale_lines.judge(session, action, got.change)
        if session.stopped:
            return refuse_stopped(session, action)
        if stale:
            session.replan = stale_lines.PLAN_STALE
            return session._refuse(action, stale_lines.PLAN_STALE, text.PLAN_STALE_WHY)
    if got.rule is None:
        if _adopted(action) and isinstance(got.fresh, ObservationBody) and session.steps.baseline is not None:
            # web-act: the put focus was planned on this fresh look; the turn's later lines compare with it
            session.steps.baseline = stale_lines.Baseline.of(got.fresh)
            session.steps.baseline.acted = True
        session.barrier.waited = False
        session.step_before = (str(action.id), got.selected)  # F061: the "before" of this step's outcome
        fresh = got.focused
        if action.verb is Verb.PUT and judged is not None and fresh is not None and fresh == judged.target_fp:
            session.resolver.rebind_put_focus(action, fresh)  # ADR 0056: the target, focused, fresh
        if rebind:
            _rebind_keys(session, action, got.fresh)  # F194: last, after plan_stale and the stop re-check
        return None
    if got.rule == FOCUS_NOT_NEEDED:  # F053: the app is on screen now; the step goes on without a bring
        session.barrier.waited = False
        session.focus.not_needed = True
        return session._refuse(action, got.rule, "already on screen")
    session.replan, session.unreachable = got.rule, got.code
    return session._refuse(action, got.rule, text.step_why(got.rule, waited=waited))


def _adopted(action: Action) -> bool:
    """web-act: a `put focus` (its target is the focus adopted from a fresh look, focus_put) is judged on that
    fresh look, made after the change: the plan can't be stale for it (after cmd+t a new tab's address bar is
    the expected change)."""
    target = action.target if isinstance(action, Action) else None
    return isinstance(target, str) and target[1:].isdigit() and int(target[1:]) >= ADOPTED_BASE


def _wants_fresh_focus(session: Session, action: Action) -> bool:
    """F194: a keys Return or shortcut (fresh_focus.rebinds) of the session's own agent, focus stale."""
    return (fresh_focus.rebinds(action) and action.agent == session.agent
            and session.resolver.focus_stale is True)  # fmt: skip


def _rebind_keys(session: Session, action: Action, body: object) -> None:
    """F194: judge this keys action on the fresh body's one focused shown row (None: stays unknown)."""
    resolver = session.resolver
    try:
        gen = resolver.table_gen()
    except LookupError:
        return
    row = fresh_focus.pick(body, bundle=session.target.bundle_id, pid=session._turn_pid, gen=gen,
                           shown=resolver.shown_rows())  # fmt: skip
    if row is None or not isinstance(body, ObservationBody):
        return
    modal, consent = fresh_focus.fresh_flags(body)
    resolver.rebind_keys_focus(action, row, modal=modal, consent=consent)
    session.barrier.rebound(action, row.fingerprint)  # the card's re-check compares with this (Rev 1 #1)


def _end_rebind(session: Session) -> None:
    session.resolver.end_keys_focus()
    session.barrier.rebound_clear()


def private_refusal(session: Session, action: Action) -> bool:
    """True when Private mode refuses the action: another app (exact compare), or an unverified pid (F042;
    moved out of session.py for size, unchanged)."""
    if session.private_app is None or not isinstance(action, Action) or action.verb in EXEMPT:
        return False
    app = action.app
    return app.bundle_id != session.private_app or app.pid is None or app.pid != session._turn_pid


def refuse_stopped(session: Session, action: Action) -> Dispatched:
    denied = Dispatched(None, "denied")
    return session._refuse(action, STOPPED, "stopped") if isinstance(action, Action) else denied


def known(session: Session, action: Action) -> bool:
    if not isinstance(action, Action) or action.target is None:
        return True  # not a ref problem; the dispatcher refuses bad input itself
    return session.resolver.knows(action.target)
