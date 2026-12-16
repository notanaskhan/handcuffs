"""Safety gate: every action on every path goes through decide() (spec S-1, S-2, plan.md 6).

Stages run in order and the most restrictive outcome wins. The gate fails closed: a stage that raises or
returns anything but a well-formed StageResult, or an empty stage list, denies. Bad input raises
GateInputError, which callers treat as deny. In Rehearsal (the default) nothing may run or ask: every
non-deny outcome becomes `rehearse`, and `would` says what Live would have done. Stages that can fail softly
(risk, F045) catch their own errors; the deny fallback is only for stages that raise. Reasons and rule ids
are ids only, never screen text or exception messages.
"""

import asyncio
import inspect
import re
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from hc.core.action import Action
from hc.core.clock import Clock, SystemClock
from hc.core.ids import ActionId
from hc.core.refs import AgentRef, AppRef


class Outcome(StrEnum):
    ALLOW = "allow"
    CONFIRM_HEADS_UP = "confirm_heads_up"
    CONFIRM_MUST = "confirm_must"
    DENY = "deny"
    REHEARSE = "rehearse"


STRICTNESS = {Outcome.ALLOW: 0, Outcome.CONFIRM_HEADS_UP: 1, Outcome.CONFIRM_MUST: 2, Outcome.DENY: 3}
RULE_ID = re.compile(r"[a-z_]+\.[a-z0-9_]+")
INTERNAL_ERROR = "gate.internal_error"
_PROPAGATE = (KeyboardInterrupt, SystemExit, asyncio.CancelledError, GeneratorExit)


class Mode(StrEnum):
    REHEARSAL = "rehearsal"
    LIVE = "live"


class GateInputError(ValueError):
    """decide() was called with something that isn't an Action and a GateContext. Treat as deny."""


@dataclass(frozen=True, slots=True)
class GateContext:
    """What the stages may look at. Grows with profile/allowed apps, claims, private mode and table gen."""

    resolver: Any
    mode: Mode = Mode.REHEARSAL
    ui_language: str | None = None

    def __post_init__(self) -> None:
        if type(self.mode) is not Mode:
            raise TypeError("GateContext.mode must be a Mode (never a string or a bool)")
        if not callable(getattr(self.resolver, "resolve", None)):
            raise TypeError("GateContext.resolver must have resolve()")
        if self.ui_language is not None and not isinstance(self.ui_language, str):
            raise TypeError("GateContext.ui_language must be a str or None")


@dataclass(frozen=True, slots=True)
class StageResult:
    outcome: Outcome
    rule_ids: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class GateDecision:
    decision_id: str
    action_id: ActionId
    agent: AgentRef
    app: AppRef
    mode: Mode
    outcome: Outcome
    would: Outcome | None
    rule_ids: tuple[str, ...]
    reasons: tuple[str, ...]
    elapsed_ms: float


def new_decision_id() -> str:
    return f"dec_{secrets.token_hex(12)}"


def _well_formed(result: object) -> bool:
    # Exact type: Outcome is a StrEnum, so the plain string "deny" would otherwise pass as equal.
    if not isinstance(result, StageResult) or type(result.outcome) is not Outcome:
        return False
    if result.outcome not in STRICTNESS:
        return False
    ids_ok = isinstance(result.rule_ids, tuple) and all(
        isinstance(r, str) and RULE_ID.fullmatch(r) for r in result.rule_ids
    )
    reasons_ok = isinstance(result.reasons, tuple) and all(isinstance(r, str) for r in result.reasons)
    needs_id = result.outcome is not Outcome.ALLOW and not result.rule_ids
    return ids_ok and reasons_ok and not needs_id


async def _run(stage: Any, action: Action, ctx: GateContext) -> StageResult:
    name = str(getattr(stage, "name", type(stage).__name__))[:64]
    try:
        result = stage(action, ctx)
        if inspect.isawaitable(result):
            result = await result
    except _PROPAGATE:
        raise
    except BaseException:  # fail closed; the message may hold anything, so it is never recorded
        return StageResult(Outcome.DENY, (INTERNAL_ERROR,), (f"stage:{name}",))
    if not _well_formed(result):
        return StageResult(Outcome.DENY, (INTERNAL_ERROR,), (f"stage:{name}:bad-result",))
    assert isinstance(result, StageResult)
    return result


class Gate:
    def __init__(self, stages: Sequence[Any], clock: Clock | None = None) -> None:
        self._stages = tuple(stages)
        self._clock = clock or SystemClock()

    async def decide(self, action: Action, ctx: GateContext) -> GateDecision:
        if not isinstance(action, Action) or not isinstance(ctx, GateContext):
            raise GateInputError("decide() needs an Action and a GateContext")
        start = self._clock.monotonic_ns()
        results = [await _run(stage, action, ctx) for stage in self._stages]
        if not results:
            results = [StageResult(Outcome.DENY, ("gate.no_stages",))]
        outcome = max((r.outcome for r in results), key=STRICTNESS.__getitem__)
        deciding = [r for r in results if r.outcome is outcome and outcome is not Outcome.ALLOW]
        others = [r for r in results if r.outcome is not outcome and r.outcome is not Outcome.ALLOW]
        rule_ids = _unique(rid for r in deciding + others for rid in r.rule_ids)
        reasons = _unique(reason for r in deciding + others for reason in r.reasons)
        would = None
        if ctx.mode is not Mode.LIVE and outcome is not Outcome.DENY:
            outcome, would = Outcome.REHEARSE, outcome
        elapsed = (self._clock.monotonic_ns() - start) / 1e6
        return GateDecision(new_decision_id(), action.id, action.agent, action.app, ctx.mode, outcome, would,
                            rule_ids, reasons, elapsed)  # fmt: skip


def _unique(items: Any) -> tuple[str, ...]:
    return tuple(dict.fromkeys(items))
