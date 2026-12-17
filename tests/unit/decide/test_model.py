"""F046: ModelDecider on F016's stream_turn, strict parsing and stream cleanup (F046 contract rev 2)."""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.decide.check import check_decision
from hc.decide.model import ModelDecider
from hc.decide.verdict import DecisionAnswer
from hc.providers.base import Chunk, ProviderRequest
from hc.providers.fake import Duplicate, Fail, FakeProvider, Stall, Step, Text
from unit.decide.support import SECRET, Spans, factory, question

ASK, NO_RISK, DENY = DecisionAnswer.ASK, DecisionAnswer.NO_RISK, DecisionAnswer.DENY


class Chunks:
    """A provider that yields exactly the given chunks (for truncated markers and odd seqs)."""

    name = "fake"

    def __init__(self, chunks: Sequence[Chunk]) -> None:
        self.chunks, self.closed = tuple(chunks), False

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        try:
            for chunk in self.chunks:
                yield chunk
        finally:
            self.closed = True


def decider(provider: Any, spans: Spans | None = None, make: Any = None) -> ModelDecider:
    return ModelDecider(provider, make or factory(), clock=FakeClock(), timing=spans or Spans())


def check(provider: Any, timeout_s: float = 0.4, make: Any = None) -> tuple[DecisionAnswer, str, Spans]:
    spans = Spans()
    d = decider(provider, spans, make)
    verdict = asyncio.run(check_decision(d, question(), clock=FakeClock(), timing=spans, timeout_s=timeout_s))
    [span] = spans.named("decision")
    return verdict.answer, span["outcome"], spans


def script(*steps: Step) -> FakeProvider:
    return FakeProvider(steps)


@pytest.mark.parametrize(
    ("steps", "want"),
    [((Text("no_risk"),), NO_RISK), ((Text("ask"),), ASK), ((Text("deny"),), DENY),
     ((Text("no_"), Text("risk")), NO_RISK), ((Text("n"), Text("o_ri"), Text("sk\n")), NO_RISK),
     ((Text(" "), Text("deny"), Text(" ")), DENY), ((Text(""), Text("ask"), Text("")), ASK)],
)  # fmt: skip
def test_valid_output_passes_through(steps: tuple[Step, ...], want: DecisionAnswer) -> None:
    answer, outcome, _ = check(script(*steps))
    assert (answer, outcome) == (want, want.value)


@pytest.mark.parametrize(
    "steps",
    [(Text("no_risk"), Text("no_risk")), (Text(" NO_RISK"),), (Text("no_risk\nask"),), (Text('{"a": 1}'),),
     (Text(""),), (), (Text("maybe"),), (Text("no_"), Text("risk"), Duplicate(1)), (Text("Ask"),)],
)  # fmt: skip
def test_malformed_output_asks(steps: tuple[Step, ...]) -> None:
    answer, outcome, _ = check(script(*steps))
    assert (answer, outcome) == (ASK, "malformed")


def test_output_over_32_characters_is_malformed_and_reading_stops() -> None:
    provider = script(*(Text("a" * 10) for _ in range(10)))
    answer, outcome, _ = check(provider)
    assert (answer, outcome) == (ASK, "malformed")
    assert provider.pulls < 10 and provider.closed


def test_32_characters_of_padding_still_parse() -> None:
    assert check(script(Text(" " * 29 + "ask")))[:2] == (ASK, "ask")


def test_a_truncated_marker_is_malformed() -> None:
    provider = Chunks([Chunk(0, "no_risk"), Chunk(1, "", truncated=True)])
    assert check(provider)[:2] == (ASK, "malformed")


def test_a_repeated_or_skipped_seq_is_malformed() -> None:
    assert check(Chunks([Chunk(0, "no_"), Chunk(0, "risk")]))[:2] == (ASK, "malformed")
    assert check(Chunks([Chunk(0, "no_"), Chunk(2, "risk")]))[:2] == (ASK, "malformed")


@pytest.mark.parametrize("steps", [(Fail(SECRET),), (Text("no_"), Fail("mid-turn"))])
def test_a_provider_error_asks_with_an_error_span(steps: tuple[Step, ...]) -> None:
    answer, outcome, spans = check(script(*steps))
    assert (answer, outcome) == (ASK, "error")
    assert spans.named("inference")[0]["outcome"] == "error"


def test_a_stalled_stream_times_out_and_is_closed() -> None:
    provider = script(Stall())
    answer, outcome, _ = check(provider, timeout_s=0.02)
    assert (answer, outcome) == (ASK, "timeout")
    assert provider.closed


def test_a_stall_after_a_partial_answer_times_out_and_is_closed() -> None:
    provider = script(Text("no_"), Stall())
    assert check(provider, timeout_s=0.02)[:2] == (ASK, "timeout")
    assert provider.closed


def test_cancel_closes_the_stream_and_propagates() -> None:
    provider = script(Text("no_"), Stall())

    async def go() -> None:
        task = asyncio.ensure_future(
            check_decision(decider(provider), question(), clock=FakeClock(), timing=Spans(), timeout_s=5)
        )
        for _ in range(20):
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert provider.closed


def test_the_request_comes_from_the_injected_factory() -> None:
    seen: list[ProviderRequest] = []
    q = question()
    asyncio.run(decider(script(Text("ask")), make=factory(seen=seen)).decide(q))
    [req] = seen
    assert req.agent == q.agent and req.app == q.app and req.max_output_tokens <= 8


@pytest.mark.parametrize("make", [lambda q: "not a request", lambda q: 1 / 0])
def test_a_bad_factory_asks_with_an_error_span(make: Any) -> None:
    assert check(script(Text("no_risk")), make=make)[:2] == (ASK, "error")


@pytest.mark.parametrize(
    ("provider", "make"), [(object(), factory()), (script(Text("ask")), "not callable")]
)  # fmt: skip
def test_construction_is_validated(provider: Any, make: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        ModelDecider(provider, make, clock=FakeClock(), timing=Spans())


@pytest.mark.parametrize("bad", [0, -1.0, float("inf"), float("nan")])
def test_stream_timeouts_are_validated(bad: float) -> None:
    with pytest.raises(ValueError):
        ModelDecider(script(), factory(), clock=FakeClock(), timing=Spans(), first_chunk_timeout_s=bad)
    with pytest.raises(ValueError):
        ModelDecider(script(), factory(), clock=FakeClock(), timing=Spans(), idle_timeout_s=bad)
