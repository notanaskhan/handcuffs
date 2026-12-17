"""F092 test step 2: heuristic first, then the model (400 ms on a fake clock), then the fail-closed default.

The model path is the real ModelDecider + stream_turn over a FakeProvider; the timer is fake, so the 400 ms
pass without real time.
"""

import asyncio
from typing import Any

import pytest

from hc.decide.answers import DEFAULTS, TEMPLATE_RISK
from hc.decide.check import ABANDON_S, DEFAULT_TIMEOUT_S
from hc.decide.checks import CheckResult, DecisionChecks
from hc.decide.fake import FakeDecider, Raise
from hc.decide.from_action import ScreenChange, Verify
from hc.decide.verdict import DecisionAnswer, Verdict
from hc.providers.fake import Fail, Stall, Text
from hc.safety.gate import STAGE_TIMEOUT_S
from unit.decide.check_support import (
    DEFAULT_ANSWERS,
    UNSURE_QUESTIONS,
    VALID_DEFINITE,
    CountingProvider,
    FakeTimer,
    addressed_q,
    answering,
    checks,
    settle,
    stale_q,
    stalling,
    step_q,
)
from unit.decide.support import Spans, question

KINDS = sorted(UNSURE_QUESTIONS)
SPAN = {
    "addressed": "decision_addressed",
    "step_done": "decision_step_done",
    "plan_stale": "decision_plan_stale",
}


async def ask(c: DecisionChecks, kind: str, q: Any) -> CheckResult:
    result: CheckResult = await getattr(c, kind)(q)
    return result


def run(c: DecisionChecks, kind: str, q: Any) -> CheckResult:
    return asyncio.run(ask(c, kind, q))


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("answer", ["yes", "no", "done", "not_done", "fresh", "stale"])
def test_a_valid_definite_model_answer_is_used(kind: str, answer: str) -> None:
    if answer not in VALID_DEFINITE[kind]:
        return
    spans = Spans()
    provider = answering(answer)
    q = UNSURE_QUESTIONS[kind]()
    result = run(checks(provider, spans=spans), kind, q)
    assert (result.answer.value, result.source, result.bound_to) == (answer, "model", q.bound_to)
    assert provider.calls == 1 and [s["outcome"] for s in spans.named(SPAN[kind])] == [answer]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(("script", "outcome"), [
    ([Text("unsure")], "unsure"),
    ([Text("maybe")], "malformed"),
    ([Text("no_risk")], "malformed"),
    ([Text("yes"), Text(" no")], "malformed"),
    ([Fail("boom")], "error"),
])  # fmt: skip
def test_a_bad_model_answer_gives_the_default(kind: str, script: list[Any], outcome: str) -> None:
    spans = Spans()
    result = run(checks(CountingProvider(script), spans=spans), kind, UNSURE_QUESTIONS[kind]())
    assert (result.answer.value, result.source) == (DEFAULT_ANSWERS[kind], "default")
    assert [s["outcome"] for s in spans.named(SPAN[kind])] == [outcome]


@pytest.mark.parametrize("kind", KINDS)
def test_timeout_on_the_fake_clock_gives_the_default_at_exactly_400_ms(kind: str) -> None:
    async def go() -> None:
        timer, spans, provider = FakeTimer(), Spans(), stalling()
        task = asyncio.create_task(ask(checks(provider, timer, spans), kind, UNSURE_QUESTIONS[kind]()))
        await settle()
        assert timer.sleepers == 1
        timer.advance(0.399)
        await settle()
        assert not task.done()
        timer.advance(0.001)
        result = await asyncio.wait_for(task, 2)
        assert (result.answer.value, result.source) == (DEFAULT_ANSWERS[kind], "default")
        [span] = spans.named(SPAN[kind])
        assert (span["outcome"], span["ms"]) == ("timeout", 400.0)
        assert provider.closed  # the stream was closed on the timeout

    asyncio.run(go())


@pytest.mark.parametrize("kind", KINDS)
def test_offline_gives_the_default_with_no_call(kind: str) -> None:
    spans = Spans()
    result = run(checks(None, spans=spans), kind, UNSURE_QUESTIONS[kind]())
    assert (result.answer.value, result.source) == (DEFAULT_ANSWERS[kind], "default")
    assert [s["outcome"] for s in spans.named(SPAN[kind])] == ["offline"]


@pytest.mark.parametrize(("kind", "q", "want"), [
    ("addressed", lambda: addressed_q("Nova, open it"), "yes"),
    ("addressed", lambda: addressed_q("Orion, open it"), "no"),
    ("step_done", lambda: step_q(Verify.FAILED), "not_done"),
    ("step_done", lambda: step_q(Verify.VERIFIED), "done"),
    ("plan_stale", lambda: stale_q(ScreenChange(refs_missing=1)), "stale"),
    ("plan_stale", lambda: stale_q(ScreenChange(same_gen=True)), "fresh"),
])  # fmt: skip
def test_a_sure_heuristic_never_asks_the_model(kind: str, q: Any, want: str) -> None:
    spans = Spans()
    provider = answering("unsure")
    result = run(checks(provider, spans=spans), kind, q())
    assert (result.answer.value, result.source) == (want, "heuristic") and provider.calls == 0
    assert [s["outcome"] for s in spans.named(SPAN[kind])] == ["heuristic"]


@pytest.mark.parametrize("kind", KINDS)
def test_result_is_a_definite_model_answer_or_exactly_the_default(kind: str) -> None:
    """Property table: whatever the model does, nothing else is possible."""
    values = ["yes", "no", "unsure", "done", "not_done", "fresh", "stale", "ask", "deny", "no_risk", "", "?"]
    for value in values:
        result = run(checks(answering(value)), kind, UNSURE_QUESTIONS[kind]())
        if value in VALID_DEFINITE[kind]:
            assert (result.answer.value, result.source) == (value, "model")
        else:
            assert (result.answer.value, result.source) == (DEFAULT_ANSWERS[kind], "default")
    for decider in (FakeDecider([Raise(RuntimeError("x"))]), FakeDecider([None])):
        c = checks(None)
        c = DecisionChecks(decider=decider, clock=c.clock, timing=c.timing, gate_limit_s=STAGE_TIMEOUT_S)
        result = run(c, kind, UNSURE_QUESTIONS[kind]())
        assert (result.answer.value, result.source) == (DEFAULT_ANSWERS[kind], "default")


def test_risky_is_f046_check_decision_and_none_when_offline() -> None:
    q = question()
    assert asyncio.run(checks(None).risky(q)) is None
    verdict = asyncio.run(checks(answering("deny")).risky(q))
    assert verdict == Verdict(action_id=q.action_id, answer=DecisionAnswer.DENY)
    assert asyncio.run(checks(answering("yes")).risky(q)).answer is DecisionAnswer.ASK
    assert DEFAULTS[TEMPLATE_RISK] is DecisionAnswer.ASK


def test_risky_times_out_to_ask_on_the_fake_clock() -> None:
    async def go() -> Verdict | None:
        timer, spans = FakeTimer(), Spans()
        task = asyncio.create_task(checks(stalling(), timer, spans).risky(question()))
        await settle()
        timer.advance(DEFAULT_TIMEOUT_S)
        verdict = await asyncio.wait_for(task, 2)
        assert [(s["outcome"], s["ms"]) for s in spans.named("decision")] == [("timeout", 400.0)]
        return verdict

    verdict = asyncio.run(go())
    assert verdict is not None and verdict.answer is DecisionAnswer.ASK


@pytest.mark.parametrize("kind", KINDS)
def test_each_check_takes_only_its_own_question_type(kind: str) -> None:
    others = [k for k in KINDS if k != kind]
    with pytest.raises(TypeError):
        run(checks(None), kind, UNSURE_QUESTIONS[others[0]]())
    with pytest.raises(TypeError):
        asyncio.run(checks(None).risky(UNSURE_QUESTIONS[kind]()))  # type: ignore[arg-type]


@pytest.mark.parametrize("timeout_s", [STAGE_TIMEOUT_S - ABANDON_S, 0.95, 1.0, 5.0])
def test_a_timeout_that_would_not_end_inside_the_gate_limit_is_refused(timeout_s: float) -> None:
    c = checks(None)
    with pytest.raises(ValueError, match="gate"):
        DecisionChecks(decider=None, clock=c.clock, timing=c.timing, gate_limit_s=STAGE_TIMEOUT_S,
                       timeout_s=timeout_s)  # fmt: skip


def test_the_default_timeout_fits_inside_the_gate_limit() -> None:
    assert DEFAULT_TIMEOUT_S + ABANDON_S < STAGE_TIMEOUT_S
    assert checks(None).timeout_s == 0.4


def test_checks_are_frozen() -> None:
    c = checks(None)
    with pytest.raises(AttributeError):
        c.decider = FakeDecider([])  # type: ignore[misc]


def test_cancel_propagates_and_closes_the_stream() -> None:
    async def go() -> CountingProvider:
        provider = stalling()
        task = asyncio.create_task(checks(provider).plan_stale(stale_q()))
        await settle()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return provider

    provider = asyncio.run(go())
    assert provider.calls == 1 and provider.closed


def test_spans_hold_no_content() -> None:
    canary = "CANARY-F092"
    spans = Spans()
    c = checks(answering("yes"), spans=spans)
    asyncio.run(c.addressed(addressed_q(f"{canary} please")))
    asyncio.run(c.step_done(step_q(after=canary)))
    asyncio.run(c.plan_stale(stale_q()))
    assert spans.calls and canary not in repr(spans.calls)
    for span in spans.calls:
        if span["span"].startswith("decision"):
            assert set(span) <= {"agent", "turn", "action", "span", "ms", "app", "outcome"}


def test_a_broken_span_recorder_never_changes_a_result() -> None:
    from unit.decide.support import BrokenSpans

    c = checks(answering("yes"))
    broken = DecisionChecks(decider=c.decider, clock=c.clock, timing=BrokenSpans(),
                            gate_limit_s=STAGE_TIMEOUT_S, sleep=c.sleep)  # fmt: skip
    result = run(broken, "addressed", addressed_q())
    assert result.answer.value == "yes"


def test_stalling_provider_script_is_cancellable() -> None:
    assert isinstance(stalling().script[0], Stall)


def test_decision_spans_pass_the_real_timing_log(tmp_path: Any) -> None:
    from unit.decide.support import timing_log

    log, clock, path = timing_log(tmp_path)
    c = checks(None)
    real = DecisionChecks(decider=None, clock=clock, timing=log, gate_limit_s=STAGE_TIMEOUT_S)
    for kind in KINDS:
        run(real, kind, UNSURE_QUESTIONS[kind]())
    run(real, "plan_stale", stale_q(ScreenChange(same_gen=True)))
    log.close()
    text = path.read_text()
    assert all(name in text for name in SPAN.values()) and '"offline"' in text and '"heuristic"' in text
    assert c.routed is False
