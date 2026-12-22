"""web-act: after each submitted line, the run's trail (hc.session.progress_watch) and one step diagnostics
line (hc.telemetry.steps_log: ids, the verb and closed values only). Never raises into the turn."""

import contextlib
from typing import Any

from hc.act.dispatcher import Dispatched
from hc.core.action import Action
from hc.safety.gate import GateDecision


def step(session: Any, progress: Any, action: Action, done: Dispatched, n: int) -> None:
    with contextlib.suppress(Exception):
        progress.trail.add(action, done, session.resolver)
    log = getattr(progress, "diag", None)
    if log is None:
        return
    with contextlib.suppress(Exception):
        decision = done.decision
        gate = decision.outcome.value if type(decision) is GateDecision else None
        rules: tuple[object, ...] = decision.rule_ids if type(decision) is GateDecision else ()
        if not rules and done.event == "denied" and isinstance(session.replan, str):
            rules = (session.replan,)  # a session refusal before the gate (stale, re-check)
        log.step(agent=action.agent.id, run=progress.run, turn=action.turn, step=n, verb=action.verb,
                 app=action.app.bundle_id, gate=gate, rules=rules, event=done.event, status=done.status,
                 reason=done.reason, via=done.via)  # fmt: skip


def replan(session: Any, progress: Any, why: str) -> None:
    log = getattr(progress, "diag", None)
    if log is not None:
        with contextlib.suppress(Exception):
            log.replan(agent=session.agent.id, run=progress.run, why=why, turns=progress.turns)


def end(session: Any, progress: Any, code: int) -> None:
    log = getattr(progress, "diag", None)
    if log is None:
        return
    with contextlib.suppress(Exception):
        log.end(agent=session.agent.id, run=progress.run, end=progress.ended or "exit", code=code,
                steps=progress.steps, turns=progress.turns)  # fmt: skip
    with contextlib.suppress(Exception):
        log.close()
