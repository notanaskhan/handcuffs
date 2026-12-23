"""DecisionChecks: the four bounded checks with their offline fallbacks (F092, ADR 0018). Decide interface.

One per session, built by session code (`session/decisions_wiring.py`) and put on `GateContext.checks`.
`decider` is the routed decisions model (decide.model.ModelDecider), or None when routing has no decisions
job: then every check is heuristics only ("offline"). This module imports no provider code.

Order in each non-gate check: heuristic first, then the model, then the fail-closed default.
1. the pure heuristic (decide.heuristics); a sure answer is returned (`source=heuristic`) and the model is
   never asked, so screen text can't talk past it;
2. unsure, with a decider: `ask_bounded` (400 ms on the injected `sleep`); a valid definite answer is
   returned (`source=model`);
3. otherwise (no decider, timeout, malformed, error, or the model's own `unsure`): the template's default
   (`source=default`): addressed `unsure`, step done `unsure`, plan stale `stale`.
`grant` (music-fixes, human 2026-12-22) has no heuristic: the model's `yes` / `no`, else `yes` (asks).
`returns` (return-smart, ADR 0072) has none either: the model's `search` / `send`, else `send` (asks).
`risky` is F046's check_decision (ADR 0007: a failure is `ask`), asked for every action the gate's
`risk_model` stage sends; with no decider it returns None (the gate keeps exactly the F045 heuristics) and
records nothing. Each result is bound to the action (or the addressed question) it was asked about.
Every check records one content-free span (decide.answers.SPAN_NAMES): ids, ms and the outcome only.
None of these results reaches the gate except `risky`'s Verdict, and none ever produces an act.
"""

import asyncio
import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from hc.core.clock import Clock
from hc.core.spans import SpanRecorder
from hc.decide.addressed import AddressedQuestion
from hc.decide.answers import (
    DEFAULTS,
    SPAN_NAMES,
    TEMPLATE_ADDRESSED,
    TEMPLATE_GRANT,
    TEMPLATE_PLAN_STALE,
    TEMPLATE_RETURN,
    TEMPLATE_STEP_DONE,
    UNSURE,
)
from hc.decide.check import (
    ABANDON_S,
    DEFAULT_TIMEOUT_S,
    Decider,
    Sleep,
    ask_bounded,
    check_decision,
    check_timeout_s,
    record_span,
)
from hc.decide.from_action import StaleQuestion, StepQuestion
from hc.decide.grant_question import GrantQuestion as GrantQuestion  # re-exported for safety (interface)
from hc.decide.heuristics import addressed_guess, stale_guess, step_guess
from hc.decide.question import DecisionQuestion
from hc.decide.return_question import ReturnQuestion as ReturnQuestion  # re-exported for safety (interface)
from hc.decide.verdict import Verdict

SOURCES = frozenset({"heuristic", "model", "default"})


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckResult:
    template: str
    answer: StrEnum
    source: str  # heuristic | model | default
    bound_to: str  # the action id (step done, plan stale) or the question id (addressed) it answers

    def __post_init__(self) -> None:
        if self.source not in SOURCES:
            raise ValueError("CheckResult.source must be heuristic, model or default")


@dataclass(frozen=True, slots=True, kw_only=True)
class DecisionChecks:
    decider: Decider | None
    clock: Clock
    timing: SpanRecorder
    gate_limit_s: float  # the gate's per-stage limit: the check (timeout + abandon) must end well inside it
    timeout_s: float = DEFAULT_TIMEOUT_S
    sleep: Sleep = asyncio.sleep

    def __post_init__(self) -> None:
        check_timeout_s(self.timeout_s)
        limit = self.gate_limit_s
        if not isinstance(limit, (int, float)) or type(limit) is bool or not math.isfinite(limit):
            raise ValueError("gate_limit_s must be a finite number")
        if self.timeout_s + ABANDON_S >= limit:
            raise ValueError("timeout_s + ABANDON_S must stay under the gate's per-stage limit")
        if self.decider is not None and not callable(getattr(self.decider, "decide", None)):
            raise TypeError("decider must have decide()")
        if not callable(self.sleep):
            raise TypeError("sleep must be callable")

    @property
    def routed(self) -> bool:
        return self.decider is not None

    async def risky(self, question: DecisionQuestion) -> Verdict | None:
        """F046's risk verdict, or None with no decisions model (the gate keeps the F045 heuristics)."""
        if type(question) is not DecisionQuestion:
            raise TypeError("risky needs a DecisionQuestion")
        if self.decider is None:
            return None
        return await check_decision(self.decider, question, clock=self.clock, timing=self.timing,
                                    timeout_s=self.timeout_s, sleep=self.sleep)  # fmt: skip

    async def addressed(self, question: AddressedQuestion) -> CheckResult:
        if type(question) is not AddressedQuestion:
            raise TypeError("addressed needs an AddressedQuestion")
        return await self._check(question, TEMPLATE_ADDRESSED, addressed_guess)

    async def step_done(self, question: StepQuestion) -> CheckResult:
        if type(question) is not StepQuestion:
            raise TypeError("step_done needs a StepQuestion")
        return await self._check(question, TEMPLATE_STEP_DONE, step_guess)

    async def plan_stale(self, question: StaleQuestion) -> CheckResult:
        if type(question) is not StaleQuestion:
            raise TypeError("plan_stale needs a StaleQuestion")
        return await self._check(question, TEMPLATE_PLAN_STALE, stale_guess)

    async def grant(self, question: GrantQuestion) -> CheckResult:
        """music-fixes: no heuristic; the model's yes or no, else the default `yes` (the gate asks)."""
        if type(question) is not GrantQuestion:
            raise TypeError("grant needs a GrantQuestion")
        return await self._check(question, TEMPLATE_GRANT, _no_guess)

    async def returns(self, question: ReturnQuestion) -> CheckResult:
        """return-smart: no heuristic; the model's search or send, else the default `send` (the gate asks)."""
        if type(question) is not ReturnQuestion:
            raise TypeError("returns needs a ReturnQuestion")
        return await self._check(question, TEMPLATE_RETURN, _no_guess)

    async def _check(self, question: Any, template: str, guess: Any) -> CheckResult:
        start = self.clock.monotonic_ns()
        span = SPAN_NAMES[template]
        try:
            sure = guess(question)
        except Exception:  # a heuristic that can't read the question is unsure
            sure = None
        if sure is not None:
            return self._done(question, template, span, start, sure, "heuristic", "heuristic")
        if self.decider is None:
            return self._done(question, template, span, start, DEFAULTS[template], "default", "offline")
        answer, outcome = await ask_bounded(
            self.decider, question, timeout_s=self.timeout_s, sleep=self.sleep
        )
        if answer is None or answer is UNSURE[template]:
            return self._done(question, template, span, start, DEFAULTS[template], "default", outcome)
        return self._done(question, template, span, start, answer, "model", outcome)

    def _done(
        self, question: Any, template: str, span: str, start: int, answer: StrEnum, source: str, outcome: str
    ) -> CheckResult:
        record_span(self.timing, self.clock, start, question, span, outcome)
        return CheckResult(template=template, answer=answer, source=source, bound_to=question.bound_to)


def _no_guess(_: object) -> None:
    return None  # grant.v1 and return.v1 have no offline heuristic: only the model (or the default) answers
