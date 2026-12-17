"""check_decision / ask_bounded: ask a Decider one bounded question and fail closed (spec S-2, F046, F092;
ADR 0007, ADR 0018).

`ask_bounded` is the generic core for all four templates (decide.answers): the only answers that pass
through are exactly the question's template answers (decide.answers.accept); everything else is a failure
with no answer: a malformed answer, a decider that runs past `timeout_s`, and any exception. The timeout is a
race with `sleep(timeout_s)` (injected: tests use a fake clock, so no real time passes). The decider runs as
its own task: at the timeout (or on cancel) it is cancelled and given ABANDON_S to clean up (close its
stream), then abandoned, so a decider that swallows cancellation can't hold the check. A caller cancel
always propagates, also during that cleanup window; a decider whose task ends cancelled while nobody cancels
the check is an error.

`check_decision` is the risk question's wrapper (F046): a failure is `ask`, never "heuristics only" (ADR
0007). It records one `decision` span with ids, the time taken and the outcome (no_risk, ask, deny, timeout,
malformed or error), never question or answer text. A span that fails to record never changes the verdict.
The verdict only ever raises the gate's outcome. CancelledError, KeyboardInterrupt and SystemExit (also
inside an exception group) propagate untouched.
"""

import asyncio
import contextlib
import math
from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Any, Protocol

from hc.core.clock import Clock
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AppRef
from hc.core.spans import SpanRecorder
from hc.decide.answers import MAX_OUTPUT_CHARS, TEMPLATE_RISK, MalformedAnswer, accept, parse_for
from hc.decide.question import DecisionQuestion
from hc.decide.verdict import DecisionAnswer, Verdict

DEFAULT_TIMEOUT_S = 0.4
ABANDON_S = 0.05
SPAN = "decision"
_PROPAGATE = (asyncio.CancelledError, KeyboardInterrupt, SystemExit)
Sleep = Callable[[float], Awaitable[None]]
__all__ = ["ABANDON_S", "DEFAULT_TIMEOUT_S", "MAX_OUTPUT_CHARS", "SPAN", "AnyQuestion", "Decider",
           "DeciderCancelled", "MalformedAnswer", "Sleep", "ask_bounded", "check_decision", "check_timeout_s",
           "parse_answer", "record_span"]  # fmt: skip


class AnyQuestion(Protocol):
    """What every decision question has (DecisionQuestion, AddressedQuestion, StepQuestion, StaleQuestion)."""

    @property
    def template(self) -> str: ...

    @property
    def agent(self) -> AgentId: ...

    @property
    def turn(self) -> TurnId | None: ...

    @property
    def app(self) -> AppRef: ...

    @property
    def action_id(self) -> ActionId | None: ...


class Decider(Protocol):
    async def decide(self, question: Any) -> object: ...


def parse_answer(text: str) -> DecisionAnswer:
    """The risk question's strict parse (F046): exactly no_risk, ask or deny."""
    return parse_for(TEMPLATE_RISK, text)  # type: ignore[return-value]  # the risk template's enum


def check_timeout_s(value: object) -> float:
    if not isinstance(value, (int, float)) or type(value) is bool or not math.isfinite(value) or value <= 0:
        raise ValueError("timeout_s must be a finite number > 0")
    return float(value)


async def check_decision(
    decider: Decider,
    question: DecisionQuestion,
    *,
    clock: Clock,
    timing: SpanRecorder,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    sleep: Sleep = asyncio.sleep,
) -> Verdict:
    if type(question) is not DecisionQuestion:
        raise TypeError("check_decision needs a DecisionQuestion")
    limit_s = check_timeout_s(timeout_s)
    start = clock.monotonic_ns()
    answer, outcome = await ask_bounded(decider, question, timeout_s=limit_s, sleep=sleep)
    record_span(timing, clock, start, question, SPAN, outcome)
    final = answer if type(answer) is DecisionAnswer else DecisionAnswer.ASK
    return Verdict(action_id=question.action_id, answer=final)


async def ask_bounded(
    decider: Decider,
    question: AnyQuestion,
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    sleep: Sleep = asyncio.sleep,
) -> tuple[StrEnum | None, str]:
    """(the answer, its outcome) or (None, timeout | malformed | error). Never raises but to propagate."""
    limit_s = check_timeout_s(timeout_s)
    try:
        raw = await _bounded(decider, question, limit_s, sleep)
        if raw is _LATE:
            return None, "timeout"
        answer = accept(question.template, raw)
        return answer, answer.value
    except _PROPAGATE:
        raise
    except BaseExceptionGroup as group:
        if group.subgroup(_PROPAGATE) is not None:
            raise
        return None, "error"
    except MalformedAnswer:
        return None, "malformed"
    except BaseException:  # fail closed; the message may hold anything, so it is never recorded
        return None, "error"


_LATE = object()


async def _bounded(decider: Decider, question: AnyQuestion, limit_s: float, sleep: Sleep) -> object:
    """The decider's answer, or _LATE once `sleep(limit_s)` has finished. Never waits on the decider past
    that; when both finish together the answer wins."""
    task = asyncio.ensure_future(decider.decide(question))
    timer = asyncio.ensure_future(sleep(limit_s))
    try:
        await asyncio.wait({task, timer}, return_when=asyncio.FIRST_COMPLETED)
    except asyncio.CancelledError:
        timer.cancel()
        await _abandon(task)
        raise
    timer.cancel()
    timer.add_done_callback(_retrieve)
    if not task.done():
        await _abandon(task)
        return _LATE
    if task.cancelled() and not _being_cancelled():
        raise DeciderCancelled("the decider ended cancelled on its own")  # an error: ask
    return task.result()


class DeciderCancelled(RuntimeError):
    """The decider's task ended cancelled while nobody was cancelling the check: treated as an error."""


def _being_cancelled() -> bool:
    current = asyncio.current_task()
    return current is not None and current.cancelling() > 0


async def _abandon(task: asyncio.Future[Any]) -> None:
    """Cancel the decider and give it ABANDON_S to clean up. asyncio.wait never raises the task's own
    errors; a cancel of this (caller's) task arriving meanwhile still propagates after the cleanup."""
    task.cancel()
    try:
        await asyncio.wait({task}, timeout=ABANDON_S)
    finally:
        task.add_done_callback(_retrieve)  # if it finishes later, its outcome is consumed, never logged


def _retrieve(task: asyncio.Future[Any]) -> None:
    if not task.cancelled():
        task.exception()


def record_span(
    timing: SpanRecorder, clock: Clock, start: int, question: AnyQuestion, span: str, outcome: str
) -> None:
    """One content-free span: ids, the app's bundle id, the time taken and the outcome. Never raises."""
    with contextlib.suppress(Exception):
        timing.span(
            agent=question.agent,
            turn=question.turn,
            action=question.action_id,
            span=span,
            ms=(clock.monotonic_ns() - start) / 1e6,
            app=question.app.bundle_id,
            outcome=outcome,
        )
