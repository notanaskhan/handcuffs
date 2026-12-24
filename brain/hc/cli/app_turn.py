"""The body of one app-tree task (F180, ADR 0036; F185, ADR 0051): `check_task`, `resolve_target`, the planner
route, `build_session` with the progress feed as its `emit`, then `task_body.run_one` (the one body `hc run`
uses; no second action path). Run text never leaves the brain except the feed's `progress` lines
(hc.app.progress); the run's out/err lines only feed `ProgressFeed.note` (counts for the ending, interact).

`TurnCtx` is what `AppTasks` hands the body (and the seam tests replace the body at, `AppTasks.turn`): the
task, its `task_seq`, its `TaskScope` (the session and the feed are registered there, and `run_one` is tracked
by it), its `GenFloor` (every observe drains the inbox first, so a late observation of a replaced task never
answers this task's request: I14; the client acks a cancel only after the observes it already had), the stage
reached and the exit code, and `turn_done()`, called the moment `run_one` returns (before `session.aclose()`):
from then on a new task waits instead of cancelling this one (Rev 2.1 R2.1-4)."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Final

from hc.app import channel
from hc.app.progress import ProgressFeed
from hc.app.result import Stage
from hc.cli.task_body import run_one, settings_for
from hc.core.refs import AppRef
from hc.session import observe_once, task_apps
from hc.session.observe_once import GenFloor, Outcome
from hc.session.run_once import check_task
from hc.session.session import build_session
from hc.session.task_scope import TaskScope

NO_OUTCOME: Final = -1  # no stage returned an outcome (it raised): classify gives failed/internal


@dataclass
class TurnEnv:
    """What the real body needs from the tree (session_cmd): never used by the seam's fakes."""

    tree: Any
    link: Any
    router: Any
    hosts: frozenset[str]
    send: Any
    lost: asyncio.Event


@dataclass
class TurnCtx:
    task: channel.Task
    task_seq: int
    scope: TaskScope
    feed: ProgressFeed
    floor: GenFloor
    state: Callable[..., None]
    turn_done: Callable[[], None]
    env: TurnEnv | None = None
    # F153: the task's confirmation pop-up (AppTasks._pop_up / _close_card); the seam's fakes have none.
    open_card: Callable[[Any, Any], Any] = field(default=lambda session, timing: None)
    close_card: Callable[[], None] = field(default=lambda: None)
    stage: Stage = "check"
    code: int = NO_OUTCOME  # set only from a returned Outcome: an exception is never "done"
    app: str | None = field(default=None)  # the resolved target's bundle id (the `replace` span)
    follow_ups: Any = None  # task-stream: the task's hc.session.follow_ups.FollowUps (the CU loop takes them)


async def real_turn(ctx: TurnCtx) -> None:
    env = ctx.env
    assert env is not None
    tree, link, cfg, task = env.tree, env.link, env.tree.cfg, ctx.task
    bad = check_task(task.text)
    if isinstance(bad, Outcome):
        ctx.code = bad.code
        return
    ctx.stage = "resolve"
    target = observe_once.resolve_target(task.app)
    if isinstance(target, Outcome):
        ctx.code = target.code
        return
    ctx.app = target.bundle_id
    ctx.stage = "route"
    route = tree.route(task.app)  # F102: the press's warmed route for this app, else a fresh one
    if isinstance(route, Outcome):
        ctx.code = route.code
        return
    ctx.stage = "build"
    session = build_session(target=AppRef(bundle_id=target.bundle_id, pid=None, name=target.name),
                            self_bundle_ids=env.hosts, emit=ctx.feed, tickets=link.issuer, clock=cfg.clock,
                            pool=route.pool, private=False, stop=tree.switch, decisions=route.decisions,
                            timing=link.timing, task_seq=ctx.task_seq, live=tree.live,
                            acts=tree.act_sender(link),
                            sends_never_ask=getattr(route, "sends", "ask") == "never_ask")  # fmt: skip
    if isinstance(session, Outcome):
        ctx.code = session.code
        await route.aclose()
        return
    ctx.feed.bind(session)
    ctx.scope.register(session)  # a cancel that already came halts it at once
    sender = session.acts
    if sender is not None:  # F120's Live app tree: acts answer through this task's router
        sender.bind(env.send)
        env.router.acts, env.router.brings = sender.results, sender.bring_results
    card = ctx.open_card(session, link.timing)  # F153: registered with the switch and this task's scope
    ctx.stage = "turn"
    ctx.state("working", channel.AppInfo(bundle_id=target.bundle_id, name=target.name))
    # F193 D9: the task bar names the app the task moved to; the next task still starts in `task.app` (L17)
    session.on_retarget = lambda app: ctx.state("working", channel.AppInfo(bundle_id=app.bundle_id,
                                                                           name=app.name))  # fmt: skip
    # F191 Rev 1 R3: this task's catalog, bound to the tree's router for this task only (token-checked unbind)
    session.apps = task_apps.for_session(session, env.send, link.authed.result(), clock=cfg.clock,
                                         timing=link.timing)  # fmt: skip
    try:
        try:
            with task_apps.bound(env.router, session.apps):
                settings = replace(settings_for(route, cfg.settings), cu_prewarm=tree.early.prewarm,
                                   follow_ups=ctx.follow_ups)  # fmt: skip
                outcome = await run_one(session, task.text, settings,
                                        switch=tree.switch, send=env.send, inbox=env.router.inbox,
                                        lost=env.lost, clock=cfg.clock, timing=link.timing, out=ctx.feed.note,
                                        err=ctx.feed.note, scope=ctx.scope, floor=ctx.floor,
                                        card=card, answered=ctx.feed.answered,
                                        asked=ctx.feed.asked)  # fmt: skip
            ctx.code = outcome.code
        finally:
            ctx.turn_done()
    finally:
        ctx.close_card()
        await session.aclose()
