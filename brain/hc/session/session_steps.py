"""The Session's refusals before the gate (split out of session.py, the one path to the dispatcher).

`Session._refused_first`, `_before_step` and `_refuse_stopped` delegate here; `Session.submit` and
`submit_confirmed` still call them by those names, so the F179 barrier-order guardrail reads session.py as
before.
- `refused_first`: a stop, an unshown or unknown ref (F098), Private mode (F042); else None.
- `before_step`: F050/F051 + F179 (c): in armed Live, the fresh observe before the gate (step_check.py); F067:
  between lines (or after a wait) a structural change asks plan_stale, and stale refuses `deny.plan_stale`.
Every refusal is the fixed denied line and record of hc.session.refusal (through `Session._refuse`).
"""

from collections.abc import Callable
from typing import TYPE_CHECKING

from hc.act.dispatcher import Dispatched
from hc.core.action import Action, Verb
from hc.core.clock import Clock
from hc.safety.focus_moved import FOCUS_NOT_NEEDED
from hc.safety.gate import Mode
from hc.safety.hard_deny import APP_TOUCHING
from hc.safety.private_mode import PRIVATE
from hc.safety.stopped import STOPPED
from hc.session import run_text as text
from hc.session import stale_lines
from hc.session.refocus import Judged
from hc.session.step_check import needs_check

if TYPE_CHECKING:
    from hc.session.session import Session

UNKNOWN_REF = "deny.unknown_ref"


def refused_first(session: Session, action: Action) -> Dispatched | None:
    if session.stopped:
        return refuse_stopped(session, action)
    if not known(session, action):
        return session._refuse(action, UNKNOWN_REF, "not in the shown table")
    if session._private_refusal(action):
        return session._refuse(action, PRIVATE, "private mode: one app only")
    return None


async def before_step(
    session: Session, action: Action, judged: Judged | None, *, armed: Callable[[], bool], clock: Clock
) -> Dispatched | None:
    """`armed` and `clock` come from the Session (the dispatcher's own chain, F048 check A)."""
    waited = session.barrier.waited
    if not (isinstance(action, Action) and needs_check(action, waited=waited, app_touching=APP_TOUCHING)
            and session.ctx.mode is Mode.LIVE and armed()):  # fmt: skip
        return None
    got = await session.steps.run(judged, action, bundle=session.target.bundle_id, pid=session._turn_pid,
                                  waited=waited, clock=clock, timing=session._timing)  # fmt: skip
    if session.stopped:
        return refuse_stopped(session, action)
    if got.rule is None and got.change is not None:  # F067: plan_stale between lines, before the gate
        stale = await stale_lines.judge(session, action, got.change)
        if session.stopped:
            return refuse_stopped(session, action)
        if stale:
            session.replan = stale_lines.PLAN_STALE
            return session._refuse(action, stale_lines.PLAN_STALE, text.PLAN_STALE_WHY)
    if got.rule is None:
        session.barrier.waited = False
        session.step_before = (str(action.id), got.selected)  # F061: the "before" of this step's outcome
        fresh = got.focused
        if action.verb is Verb.PUT and judged is not None and fresh is not None and fresh == judged.target_fp:
            session.resolver.rebind_put_focus(action, fresh)  # ADR 0056: the target, focused, fresh
        return None
    if got.rule == FOCUS_NOT_NEEDED:  # F053: the app is on screen now; the step goes on without a bring
        session.barrier.waited = False
        session.focus.not_needed = True
        return session._refuse(action, got.rule, "already on screen")
    session.replan, session.unreachable = got.rule, got.code
    return session._refuse(action, got.rule, text.step_why(got.rule, waited=waited))


def refuse_stopped(session: Session, action: Action) -> Dispatched:
    denied = Dispatched(None, "denied")
    return session._refuse(action, STOPPED, "stopped") if isinstance(action, Action) else denied


def known(session: Session, action: Action) -> bool:
    if not isinstance(action, Action) or action.target is None:
        return True  # not a ref problem; the dispatcher refuses bad input itself
    return session.resolver.knows(action.target)
