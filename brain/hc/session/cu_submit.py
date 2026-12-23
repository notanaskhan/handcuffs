"""vision-core: the gate context of one computer-use step (ADR 0073, design note § 3). Called only from
`Session.submit` / `Session.submit_confirmed` (the one choke point to the dispatcher).

- The step's resolver is its `CuView` (hit facts as target `e1`, the focus facts, the `CuStep` the input body
  is built from); every other field is the session's context (mode, labels, fence tag, Private mode, checks,
  self ids).
- Any app the task touches is claimed for this agent first (F041 scope; released with the task's other claims,
  F193 D11) and is the one allowed app for this decision: hard-deny still refuses System Settings, Passwords,
  Keychain, password managers, handcuffs itself and every other listed app by bundle id. A claim held by
  another agent denies (the scope stage).
- A `launch` gets the task's app catalog first (F192 D8, `launch_catalog.prepare`).
- The context of a step that asked for a card is kept until that step ends (`pending`), so the confirmed path
  tickets it with the same view and never with the AX table.
"""

import contextlib
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from hc.act.dispatcher import Dispatched
from hc.core.action import Action, Verb
from hc.core.claims import ClaimError
from hc.safety.gate import GateContext
from hc.session import launch_catalog

if TYPE_CHECKING:
    from hc.session.session import Session


async def context(session: Session, action: Action, view: Any) -> GateContext | Dispatched:
    """The step's context, or a refusal (stopped while the catalog was read)."""
    if not getattr(view, "cu_step", None) or not isinstance(action, Action) or action.args.get("cu") is None:
        raise TypeError("a computer-use step needs its CuView and a computer-use Action")
    with contextlib.suppress(ClaimError, ValueError):  # held by another agent: the scope stage denies
        session.claims.claim(session.agent, action.app)
        session.claimed.add(action.app.bundle_id.casefold())
    if action.verb is Verb.LAUNCH:
        refused = await launch_catalog.prepare(session, action)
        if refused is not None:
            return refused
    ctx = replace(session.ctx, resolver=view, allowed_apps=(action.app,))
    session.cu_pending = (action.id, ctx)
    return ctx


def pending(session: Session, action: object) -> GateContext | None:
    """The context a held computer-use step was decided with (its card's Yes is ticketed with it), once."""
    got = getattr(session, "cu_pending", None)
    if not isinstance(action, Action) or got is None or got[0] != action.id:
        return None
    session.cu_pending = None
    ctx: GateContext = got[1]
    return ctx
