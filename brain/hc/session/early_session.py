"""Act on partial speech (ADR 0086): the app tree's early actor, handed to hc.session.early_plan.

`actor(...)` returns the `act(state, client, batch, cancel, decisions)` the early opening calls when its reply
is only opening steps (hc.cu.early_gate). It acts only in a Live tree with no task running or queued, no stop
and no cancel, and only when the early screenshot names a front app. It builds an ordinary session for that
app as a task does (hc.cli.app_turn: `build_session` with the tree's switch, Live state and act sender, the
next task's epoch, the route's decisions job; its own app catalog bound to the router), replaced and halted
as a task scope would when the run's `Cancel` fires (an Esc, a new press, other words, a mismatched final,
Housefly speaking). It runs the batch through hc.cu.early_act (the gate judges every step; only a plain
allow is posted) and closes the session. Its progress lines go nowhere: the task that claims the opening
reports them.
"""

import contextlib
from typing import Any

from hc.core.refs import AppRef
from hc.cu import early_act
from hc.session import task_apps
from hc.session.observe_once import Outcome
from hc.session.session import build_session


def _quiet(_: str) -> None:
    return None


def _replace(session: Any) -> None:
    """What TaskScope.cancel does to a task's session (only hc.cli.app_tasks builds scopes, guardrail G-R5):
    marked replaced (no bring-back) and halted (latched, tickets revoked, claims released, unsent acts
    dropped, waits ended)."""
    session.replaced = True
    session.halt()


def actor(tree: Any, link: Any, router: Any, hosts: frozenset[str], send: Any) -> Any:
    async def act(state: Any, client: Any, batch: tuple[dict[str, Any], ...], cancel: early_act.Cancel,
                  decisions: Any = None) -> early_act.EarlyRan | None:  # fmt: skip
        if not tree.live() or tree.tasks.busy or tree.switch.stopped or cancel.cancelled:
            return None
        ctx = state.shot.result.body.context if state.shot is not None else None
        bundle = getattr(ctx, "bundle_id", None)
        if not isinstance(bundle, str) or not bundle:
            return None
        app = getattr(ctx, "app", None)
        name = app if isinstance(app, str) and app else bundle
        session = build_session(target=AppRef(bundle_id=bundle, pid=None, name=name[:255]),
                                self_bundle_ids=hosts, emit=_quiet, tickets=link.issuer, clock=tree.cfg.clock,
                                pool=None, private=False, stop=tree.switch, decisions=decisions,
                                timing=link.timing, task_seq=tree.tasks.task_seq + 1, live=tree.live,
                                acts=tree.act_sender(link))  # fmt: skip
        if isinstance(session, Outcome):
            return None
        cancel.on_cancel(lambda: _replace(session))  # security pass M4: a cancel halts it like a task's
        try:
            session.apps = task_apps.for_session(session, send, link.authed.result(), clock=tree.cfg.clock,
                                                 timing=link.timing)  # fmt: skip
            with task_apps.bound(router, session.apps):
                return await early_act.run(session, router.inbox, client, state, batch, cancel)
        finally:
            with contextlib.suppress(Exception):  # M6: a failing close never loses what ran
                await session.aclose()

    return act
