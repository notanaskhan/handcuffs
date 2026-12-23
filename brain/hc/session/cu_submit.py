"""vision-core: the gate context of one computer-use step (ADR 0073, design note § 3). Called only from
   `Session.submit` / `Session.submit_confirmed` (the one choke point to the dispatcher), under the agent's
   lock.

- `prepare` sets the session's context for the step (a registered store site, like launch_catalog's): its
  resolver is the step's `CuView` (hit facts as target `e1`, the focus facts, the `CuStep` the input body is
  built from) and its one allowed app is the app the step touches; every other field (mode, labels, fence tag,
  Private mode, checks, self ids, claims) is the session's own.
- That app is claimed for this agent first (F041 scope; released with the task's other claims, F193 D11); a
  claim held by another agent leaves the claim alone and the scope stage denies. Hard-deny still refuses
  System Settings, Passwords, Keychain, password managers, handcuffs itself and every other listed app by
  bundle id.
- A `launch` gets the task's app catalog first (F192 D8, `launch_catalog.prepare`).
- `pending` answers the confirmed path: the held step's context is still the session's (the loop waits on the
  card before its next step), so its Yes is ticketed with the same view, never the AX table.
"""

import contextlib
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from hc.act.dispatcher import Dispatched
from hc.core.action import Action, Verb
from hc.core.claims import ClaimError
from hc.session import launch_catalog, session_steps

if TYPE_CHECKING:
    from hc.session.session import Session


async def prepare(session: Session, action: Action, view: Any) -> Dispatched | None:
    """None when the session's context is this step's; else the refusal (stopped)."""
    if (
        getattr(view, "cu_step", None) is None
        or not isinstance(action, Action)
        or action.args.get("cu") is None
    ):
        raise TypeError("a computer-use step needs its CuView and a computer-use Action")
    if session.stopped:
        return session_steps.refuse_stopped(session, action)
    with contextlib.suppress(ClaimError, ValueError):  # held by another agent: the scope stage denies
        session.claims.claim(session.agent, action.app)
        session.claimed.add(action.app.bundle_id.casefold())
    if action.verb is Verb.LAUNCH:
        refused = await launch_catalog.prepare(session, action)
        if refused is not None:
            return refused
    session.ctx = replace(session.ctx, resolver=view, allowed_apps=(action.app,))
    session.cu_pending = action.id
    return None


def pending(session: Session, action: object) -> object:
    """The held step's view when `action` is the step the session's context was prepared for (once)."""
    view = session.ctx.resolver
    if (
        not isinstance(action, Action)
        or session.cu_pending != action.id
        or getattr(view, "cu_step", None) is None
    ):
        return None
    session.cu_pending = None
    return view
