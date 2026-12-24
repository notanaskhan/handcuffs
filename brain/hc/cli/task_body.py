"""The one task body both `hc run` and `hc session` use (F101, ADR 0032): there is no second action path.

`run_one` is exactly the turn `hc run` has always run once its session exists: the turn's TurnIO, then
`run_turn` as a task the run's StopSwitch tracks (so a stop cancels it). Every action therefore still goes
`Session.submit → Gate.decide → Dispatcher`. It holds no arming code and takes no `live` parameter (G-B6):
Live arming stays in `hc/cli/run_cmd.py` (F036 G1/G7). `route_for` and `settings_for` are the planner route
and the turn settings, shared so both entry points build them the same way.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hc.core.clock import Clock
from hc.session.decisions_wiring import DecisionRoute
from hc.session.observe_once import GenFloor, Inbox, Outcome
from hc.session.planner_route import PlannerRoute, load_planner
from hc.session.run_once import RunSettings, TurnCard, TurnIO, run_turn
from hc.session.session import Session
from hc.session.stop import Scope, StopSwitch, run_tracked

Line = Callable[[str], None]


def route_for(
    settings: RunSettings, clock: Clock, cache_dir: Path | None, private: bool
) -> PlannerRoute | Outcome:
    """The planner route: tests inject a provider through the session config; the CLI never does."""
    if settings.provider is not None:
        decisions = settings.decisions_provider
        route = None if decisions is None else DecisionRoute(decisions, settings.decisions_model or "fake")
        return PlannerRoute(provider=settings.provider, model=settings.model or "fake-model",
                            custom_host=settings.custom_host, decisions=route, acting=settings.acting,
                            cu=settings.cu_provider, asked=settings.asked_reader)  # fmt: skip
    return load_planner(clock, cache_dir=cache_dir, private=private)


def settings_for(route: PlannerRoute, base: RunSettings) -> RunSettings:
    return RunSettings(provider=route.provider, model=route.model, budget_tokens=base.budget_tokens,
                       reply_grace_s=base.reply_grace_s, custom_host=route.custom_host, loop=base.loop,
                       max_steps=base.max_steps, acting=route.acting if route.cu is not None else base.acting,
                       cu_provider=route.cu if route.cu is not None else base.cu_provider,
                       asked_reader=base.asked_reader if route.asked is None else route.asked)  # fmt: skip


async def run_one(
    session: Session, task: str, settings: RunSettings, *, switch: StopSwitch, send: Any, inbox: Inbox,
    lost: asyncio.Event, clock: Clock, timing: Any, out: Line, err: Line, card: TurnCard | None = None,
    scope: Scope | None = None, floor: GenFloor | None = None, answered: Line | None = None,
    asked: Line | None = None,
) -> Outcome:  # fmt: skip
    """One task's turn, tracked by the run's switch. A stop becomes the stopped outcome (hc.session.stop).
    `card` (F183) is the confirm card `hc run` builds only once armed Live (cli/run_cmd.py); the app tree
    (`hc session`) never passes one (guardrail tests/guardrails/test_live_confirm_static.py).
    `scope` and `floor` (F185, app trees only; `hc run` passes neither, guardrail G-R5): the task's own cancel
    (a replacement becomes the stopped outcome) and the tree's gen floor (an observation of one task never
    answers the next one's request)."""
    io = TurnIO(send=send, inbox=inbox, lost=lost, clock=clock, timing=timing, out=out, err=err, confirm=card,
                answered=answered, asked=asked)  # fmt: skip
    if floor is not None:
        io.floor = floor
    return await run_tracked(switch, session.agent.id, run_turn(session, task, io, settings), scope=scope)
