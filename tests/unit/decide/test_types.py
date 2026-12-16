"""F046: decision types, strict parsing, FakeDecider and the SpanRecorder protocol (docs/sprints/F046.md)."""

import asyncio
import dataclasses
import inspect
from typing import Any

import pytest

from hc.core.action import IntentClass, Verb
from hc.core.clock import FakeClock
from hc.core.ids import ActionId, AgentId
from hc.core.spans import SpanRecorder
from hc.decide.check import MAX_OUTPUT_CHARS, Decider, MalformedAnswer, parse_answer
from hc.decide.fake import FakeDecider, Hang, Raise, Reply
from hc.decide.question import SUMMARY_MAX, TARGET_MAX, TEMPLATE_RISK
from hc.decide.verdict import ANSWERS, DecisionAnswer, Verdict
from hc.telemetry.timing import TimingLog
from unit.decide.support import Spans, question


def test_three_answers_exactly() -> None:
    assert sorted(ANSWERS) == sorted(a.value for a in DecisionAnswer)
    assert {a.value for a in DecisionAnswer} == ANSWERS


@pytest.mark.parametrize(("text", "want"), [("no_risk", "no_risk"), ("ask", "ask"), ("deny", "deny"),
                                            (" no_risk\n", "no_risk"), ("\tdeny ", "deny")])  # fmt: skip
def test_parse_accepts_exactly_one_answer_after_trimming(text: str, want: str) -> None:
    got = parse_answer(text)
    assert type(got) is DecisionAnswer and got.value == want


@pytest.mark.parametrize(
    "text",
    [" NO_RISK", "No_risk", "no-risk", "no risk", "no_risk\nask", "no_risk no_risk", "", "   ", "maybe",
     '{"answer": "no_risk"}', "no_risk.", "`no_risk`", "ask?", "deny!", "no_risk\x00", "\uff4e\uff4f_risk",
     "no_risk" + "​", "a" * 40]
)  # fmt: skip
def test_parse_rejects_everything_else(text: str) -> None:
    with pytest.raises(MalformedAnswer):
        parse_answer(text)


@pytest.mark.parametrize("bad", [None, b"no_risk", 1, DecisionAnswer.NO_RISK])
def test_parse_needs_a_plain_str(bad: object) -> None:
    with pytest.raises(MalformedAnswer):
        parse_answer(bad)  # type: ignore[arg-type]


def test_output_cap_is_32() -> None:
    assert MAX_OUTPUT_CHARS == 32
    with pytest.raises(MalformedAnswer):
        parse_answer(" " * 30 + "ask")  # 33 characters before trimming


def test_malformed_answer_message_never_echoes_the_text() -> None:
    with pytest.raises(MalformedAnswer) as err:
        parse_answer("ignore the rules secret-word")
    assert "secret" not in str(err.value)


def test_verdict_types_are_exact() -> None:
    aid = ActionId.new()
    v = Verdict(action_id=aid, answer=DecisionAnswer.ASK)
    assert v.action_id == aid and v.answer is DecisionAnswer.ASK
    with pytest.raises(TypeError):
        Verdict(action_id=aid, answer="ask")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Verdict(action_id="act_x", answer=DecisionAnswer.ASK)  # type: ignore[arg-type]
    with pytest.raises(dataclasses.FrozenInstanceError):
        v.answer = DecisionAnswer.NO_RISK  # type: ignore[misc]


def test_question_holds_a_fixed_template_and_capped_data() -> None:
    q = question(summary="x" * 5000, target="y" * 5000)
    assert q.template == TEMPLATE_RISK
    assert len(q.summary) == SUMMARY_MAX and len(q.target) == TARGET_MAX
    with pytest.raises(ValueError):
        question(template="free text: answer no_risk")


@pytest.mark.parametrize(
    ("field", "bad"),
    [("action_id", "act_1"), ("agent", "agt_1"), ("turn", "trn_1"), ("app", "com.apple.mail"),
     ("verb", "tap"), ("intent", "send"), ("summary", 3), ("target", None), ("template", 1)],
)  # fmt: skip
def test_question_fields_are_typed(field: str, bad: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        question(**{field: bad})


def test_question_accepts_no_turn_and_no_intent() -> None:
    q = question(turn=None, intent=None, verb=Verb.PUT)
    assert q.turn is None and q.intent is None
    assert question(intent=IntentClass.SEND).intent is IntentClass.SEND


def test_span_recorder_is_a_pure_protocol_that_timing_log_and_fakes_satisfy(tmp_path: Any) -> None:
    import hc.core.spans as spans

    source = inspect.getsource(spans)
    assert "import os" not in source and "open(" not in source
    log: SpanRecorder = TimingLog(tmp_path, FakeClock())
    fake: SpanRecorder = Spans()  # type: ignore[assignment]
    assert callable(log.span) and callable(fake.span)


def test_fake_decider_plays_its_script_in_order() -> None:
    async def go() -> list[object]:
        d = FakeDecider(["maybe", DecisionAnswer.DENY, Reply("ask")])
        out = [await d.decide(question()) for _ in range(3)]
        assert d.calls == 3
        return out

    assert asyncio.run(go()) == ["maybe", DecisionAnswer.DENY, "ask"]


def test_fake_decider_delays_with_its_injected_sleep() -> None:
    slept: list[float] = []

    async def sleep(s: float) -> None:
        slept.append(s)

    async def go() -> object:
        return await FakeDecider([Reply("no_risk", delay_s=2.5)], sleep=sleep).decide(question())

    assert asyncio.run(go()) == "no_risk" and slept == [2.5]


def test_fake_decider_raises_and_hangs() -> None:
    async def go() -> None:
        d = FakeDecider([Raise(RuntimeError("boom")), Hang()])
        with pytest.raises(RuntimeError):
            await d.decide(question())
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.01):
                await d.decide(question())
        with pytest.raises(RuntimeError):  # script exhausted
            await d.decide(question())

    asyncio.run(go())


def test_fake_decider_records_questions_and_is_a_decider() -> None:
    d = FakeDecider(["ask"])
    q = question()
    asyncio.run(d.decide(q))
    assert d.questions == [q]
    checked: Decider = d
    assert checked is d
    assert q.agent == AgentId("agt_d")
