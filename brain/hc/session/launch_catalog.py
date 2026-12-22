"""The task's catalog for a planner `launch`, right before the gate (F192 D8, Rev 1 R7; ADR 0061).

`prepare(session, action)` runs inside `Session.submit` (per-agent lock held, after the refusals and the step
check, before the dispatcher). It is the only writer of `session.ctx.catalog`:
- only for a `launch` of the session's own agent, outside Private mode, with a TaskApps; otherwise it returns
  None and the context is unchanged (the fallback is `allowed_apps`);
- `apps.current()` (at most 300 ms, F191), then exactly one `apps.refresh()` when the name resolves to
  UNKNOWN (F191 caps refresh at one per task); a hidden, look-alike, never, ambiguous or found name never
  refreshes;
- after each await, a stop refuses the action (the fixed stopped line), so no gate decision is made; a
  task cancel (`asyncio.CancelledError`) is never caught: it leaves `submit` as today, the context unchanged;
- the snapshot stays in the context until the next launch, so the card's line and the turn's end read the
  catalog the decision was made on. The confirmed path never calls this: its act body is the recorded one.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

from hc.act.dispatcher import Dispatched
from hc.core.action import Action, Verb
from hc.core.catalog import AppCatalog
from hc.safety.hard_deny import launch_resolution
from hc.safety.launch_resolve import Kind
from hc.session import session_steps

if TYPE_CHECKING:
    from hc.session.session import Session


async def prepare(session: Session, action: Action) -> Dispatched | None:
    if (not isinstance(action, Action) or action.verb is not Verb.LAUNCH or action.agent != session.agent
            or session.private_app is not None or session.apps is None):  # fmt: skip
        return None
    catalog = await session.apps.current()
    if session.stopped:
        return session_steps.refuse_stopped(session, action)
    if _kind(session, action, catalog) is Kind.UNKNOWN:
        catalog = await session.apps.refresh()
        if session.stopped:
            return session_steps.refuse_stopped(session, action)
    session.ctx = replace(session.ctx, catalog=catalog)
    return None


def _kind(session: Session, action: Action, catalog: AppCatalog) -> Kind:
    return launch_resolution(action, replace(session.ctx, catalog=catalog)).kind
