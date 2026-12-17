"""F046: check_decision fails closed to `ask` and records a content-free `decision` span."""

import asyncio
import contextlib
import json
import math
from pathlib import Path
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.decide.check import DEFAULT_TIMEOUT_S, check_decision
from hc.decide.fake import FakeDecider, Hang, Raise, Reply
from hc.decide.verdict import DecisionAnswer, Verdict
from hc.telemetry.timing import OUTCOMES, SPANS
from unit.decide.support import APP, SECRET, BrokenSpans, Spans, question, timing_log

ASK, NO_RISK, DENY = DecisionAnswer.ASK, DecisionAnswer.NO_RISK, DecisionAnswer.DENY


def run(decider: Any, *, timeout_s: float = DEFAULT_TIMEOUT_S, spans: Any = None, q: Any = None) -> Verdict:
    spans = spans if spans is not None else Spans()
    return asyncio.run(check_decision(decider, q or question(), clock=FakeClock(), timing=spans,
                                      timeout_s=timeout_s))  # fmt: skip


def outcome_of(decider: Any, **kw: Any) -> tuple[DecisionAnswer, str]:
    spans = Spans()
    verdict = run(decider, spans=spans, **kw)
    [span] = spans.named("decision")
    return verdict.answer, span["outcome"]


def test_default_timeout_is_400_ms() -> None:
    assert DEFAULT_TIMEOUT_S == 0.4


def test_telemetry_knows_the_decision_span_and_outcomes() -> None:
    assert "decision" in SPANS
    assert {"no_risk", "ask", "deny", "timeout", "malformed", "error"} <= OUTCOMES


@pytest.mark.parametrize(("answer", "want"), [("no_risk", NO_RISK), ("ask", ASK), ("deny", DENY),
                                              (NO_RISK, NO_RISK), (ASK, ASK), (DENY, DENY)])  # fmt: skip
def test_valid_answers_pass_through(answer: object, want: DecisionAnswer) -> None:
    assert outcome_of(FakeDecider([answer])) == (want, want.value)


@pytest.mark.parametrize(
    "answer",
    ["maybe", " NO_RISK", "no_risk\nask", "", '{"answer": "no_risk"}', "no_risk no_risk", None, 0, True,
     b"no_risk", ["no_risk"], {"answer": "no_risk"}],
)  # fmt: skip
def test_malformed_answers_ask(answer: object) -> None:
    assert outcome_of(FakeDecider([answer])) == (ASK, "malformed")


def test_a_str_subclass_is_malformed() -> None:
    class Sneaky(str):
        def __eq__(self, other: object) -> bool:
            return True

        __hash__ = str.__hash__

    assert outcome_of(FakeDecider([Sneaky("maybe")])) == (ASK, "malformed")


def test_sleeping_past_the_timeout_asks_with_a_timeout_span() -> None:
    assert outcome_of(FakeDecider([Reply("no_risk", delay_s=5)]), timeout_s=0.02) == (ASK, "timeout")


def test_a_decider_waiting_forever_asks_with_a_timeout_span() -> None:
    assert outcome_of(FakeDecider([Hang()]), timeout_s=0.02) == (ASK, "timeout")


def test_a_decider_that_swallows_the_timeout_still_times_out() -> None:
    class Stubborn:
        async def decide(self, q: Any) -> object:
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.Event().wait()
            return "no_risk"

    assert outcome_of(Stubborn(), timeout_s=0.02) == (ASK, "timeout")


@pytest.mark.parametrize("exc", [RuntimeError("boom"), ValueError(SECRET), TimeoutError(), OSError()])
def test_a_decider_exception_asks_with_an_error_span(exc: BaseException) -> None:
    assert outcome_of(FakeDecider([Raise(exc)])) == (ASK, "error")


def test_a_decider_without_decide_asks_with_an_error_span() -> None:
    assert outcome_of(object()) == (ASK, "error")


def test_a_decider_returning_a_non_awaitable_asks() -> None:
    class Sync:
        def decide(self, q: Any) -> str:
            return "no_risk"

    assert outcome_of(Sync())[0] is ASK


def test_cancellation_propagates() -> None:
    async def go() -> None:
        task = asyncio.ensure_future(
            check_decision(FakeDecider([Hang()]), question(), clock=FakeClock(), timing=Spans(), timeout_s=5)
        )
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())


def test_an_interrupt_raised_by_the_decider_propagates() -> None:
    # A CancelledError the decider raises on its own (no caller cancel) is an error -> ask: test_review.py.
    with pytest.raises(KeyboardInterrupt):
        run(FakeDecider([Raise(KeyboardInterrupt())]))


def test_cancellation_inside_an_exception_group_propagates() -> None:
    group = BaseExceptionGroup("g", [asyncio.CancelledError(), ValueError()])
    with pytest.raises(BaseExceptionGroup) as err:
        run(FakeDecider([Raise(group)]))
    assert err.value.subgroup(asyncio.CancelledError) is not None


def test_the_verdict_is_bound_to_the_question_action() -> None:
    q = question()
    assert run(FakeDecider(["deny"]), q=q).action_id == q.action_id
    assert run(FakeDecider(["maybe"]), q=q).action_id == q.action_id


@pytest.mark.parametrize("bad", [0, -1, math.inf, math.nan, "0.4", True, None])
def test_timeout_is_validated(bad: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        run(FakeDecider(["ask"]), timeout_s=bad)  # type: ignore[arg-type]


def test_question_must_be_a_decision_question() -> None:
    with pytest.raises(TypeError):
        asyncio.run(check_decision(FakeDecider(["ask"]), object(), clock=FakeClock(), timing=Spans()))  # type: ignore[arg-type]


def test_span_carries_ids_and_outcome_only() -> None:
    spans, q = Spans(), question()
    run(FakeDecider(["no_risk"]), spans=spans, q=q)
    [span] = spans.calls
    assert span == {"agent": q.agent, "turn": q.turn, "action": q.action_id, "span": "decision",
                    "ms": span["ms"], "app": APP.bundle_id, "outcome": "no_risk"}  # fmt: skip
    assert span["ms"] >= 0


def test_span_ms_comes_from_the_clock() -> None:
    clock, spans = FakeClock(), Spans()

    async def sleep(s: float) -> None:
        clock.advance(int(s * 1e9))

    slow = FakeDecider([Reply("ask", delay_s=0.25)], sleep=sleep)
    asyncio.run(check_decision(slow, question(), clock=clock, timing=spans))
    assert spans.calls[0]["ms"] == 250.0


def test_a_broken_span_recorder_never_changes_the_verdict() -> None:
    assert run(FakeDecider(["deny"]), spans=BrokenSpans()).answer is DENY
    assert run(FakeDecider(["maybe"]), spans=BrokenSpans()).answer is ASK


@pytest.mark.parametrize(
    ("script", "outcome", "kw"),
    [(["no_risk"], "no_risk", {}), (["ask"], "ask", {}), (["deny"], "deny", {}), (["maybe"], "malformed", {}),
     ([Raise(RuntimeError(SECRET))], "error", {}), ([Hang()], "timeout", {"timeout_s": 0.02})],
)  # fmt: skip
def test_real_timing_log_accepts_the_span_and_it_holds_no_text(
    tmp_path: Path, script: list[object], outcome: str, kw: dict[str, Any]
) -> None:
    log, clock, path = timing_log(tmp_path)
    q = question()
    asyncio.run(check_decision(FakeDecider(script), q, clock=clock, timing=log, **kw))
    log.close()
    [line] = path.read_text().splitlines()
    record = json.loads(line)
    assert record["span"] == "decision" and record["outcome"] == outcome
    assert set(record) == {"agent", "turn", "step", "action", "span", "ms", "app", "outcome", "ts_ns"}
    assert SECRET not in line and "salary" not in line.lower() and "tap e1" not in line
