"""check_decision: ask a Decider about one action and fail closed (spec S-2, F046; ADR 0007).

The only answers that pass through are exactly `no_risk`, `ask` and `deny`. Everything else becomes `ask`:
a malformed answer (anything but a DecisionAnswer or a plain str that parses strictly), a decider that runs
past `timeout_s`, and any exception. The decider runs as its own task: at the timeout (or on cancel) it is
cancelled and given ABANDON_S to clean up (close its stream), then abandoned, so a decider that swallows
cancellation can't hold the check. A caller cancel always propagates, also during that cleanup window; a
decider whose task ends cancelled while nobody cancels the check is an error. A timeout is `ask`, not
"heuristics only": stricter than plan.md 6, as the F046 test steps say (ADR 0007).

The verdict only ever raises the gate's outcome: the risk stage combines it most-restrictive with its own
heuristics, so `no_risk` lowers nothing. Each call records one `decision` span with ids, the time taken
and the outcome (no_risk, ask, deny, timeout, malformed or error), never question or answer text. A span
that fails to record never changes the verdict. CancelledError, KeyboardInterrupt and SystemExit (also
inside an exception group) propagate untouched.
"""

import asyncio
import contextlib
import math
from typing import Any, Protocol

from hc.core.clock import Clock
from hc.core.spans import SpanRecorder
from hc.decide.question import DecisionQuestion
from hc.decide.verdict import DecisionAnswer, Verdict

DEFAULT_TIMEOUT_S = 0.4
ABANDON_S = 0.05
MAX_OUTPUT_CHARS = 32
SPAN = "decision"
_PROPAGATE = (asyncio.CancelledError, KeyboardInterrupt, SystemExit)
_BY_VALUE = {a.value: a for a in DecisionAnswer}


class MalformedAnswer(ValueError):
    """The answer was not exactly one of no_risk, ask, deny. The message never holds the answer text."""


class Decider(Protocol):
    async def decide(self, question: DecisionQuestion) -> DecisionAnswer: ...


def parse_answer(text: str) -> DecisionAnswer:
    """Strict: at most MAX_OUTPUT_CHARS characters, and the whole trimmed text is exactly one answer."""
    if type(text) is not str or len(text) > MAX_OUTPUT_CHARS:
        raise MalformedAnswer("answer is not a short plain string")
    answer = _BY_VALUE.get(text.strip())
    if answer is None:
        raise MalformedAnswer("answer is not exactly no_risk, ask or deny")
    return answer


def _accept(raw: object) -> DecisionAnswer:
    if type(raw) is DecisionAnswer:
        return raw
    return parse_answer(raw)  # type: ignore[arg-type]  # anything but a plain str is malformed there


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
) -> Verdict:
    if type(question) is not DecisionQuestion:
        raise TypeError("check_decision needs a DecisionQuestion")
    limit_s = check_timeout_s(timeout_s)
    start = clock.monotonic_ns()
    answer, outcome = DecisionAnswer.ASK, "error"
    try:
        raw = await _bounded(decider, question, limit_s)
        if raw is _LATE:
            outcome = "timeout"
        else:
            answer = _accept(raw)
            outcome = answer.value
    except _PROPAGATE:
        raise
    except BaseExceptionGroup as group:
        if group.subgroup(_PROPAGATE) is not None:
            raise
        outcome = "error"
    except MalformedAnswer:
        outcome = "malformed"
    except BaseException:  # fail closed; the message may hold anything, so it is never recorded
        outcome = "error"
    if outcome != answer.value:
        answer = DecisionAnswer.ASK
    _record(timing, clock, start, question, outcome)
    return Verdict(action_id=question.action_id, answer=answer)


_LATE = object()


async def _bounded(decider: Decider, question: DecisionQuestion, limit_s: float) -> object:
    """The decider's answer, or _LATE once limit_s has passed. Never waits on the decider past that."""
    task = asyncio.ensure_future(decider.decide(question))
    try:
        done, _ = await asyncio.wait({task}, timeout=limit_s)
    except asyncio.CancelledError:
        await _abandon(task)
        raise
    if not done:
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


def _record(timing: SpanRecorder, clock: Clock, start: int, question: DecisionQuestion, outcome: str) -> None:
    with contextlib.suppress(Exception):
        timing.span(
            agent=question.agent,
            turn=question.turn,
            action=question.action_id,
            span=SPAN,
            ms=(clock.monotonic_ns() - start) / 1e6,
            app=question.app.bundle_id,
            outcome=outcome,
        )
