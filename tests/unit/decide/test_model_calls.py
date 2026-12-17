"""F151: ModelDecider records each decisions-model call (ids, names, counts) without changing any decision.

docs/sprints/F151.md sections 1 and 6, rev 2 items 3 and 4, optional a. Offline: FakeProvider, fake timer.
"""

import asyncio
import dataclasses
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.decide.calls import DecisionCall
from hc.decide.check import ask_bounded, check_decision
from hc.decide.model import ModelDecider
from hc.decide.verdict import DecisionAnswer
from hc.providers.base import ProviderRequest
from hc.providers.fake import Duplicate, Fail, FakeProvider, Report, Stall, Step, Text
from hc.telemetry.usage import Usage
from unit.decide.check_support import FakeTimer, settle
from unit.decide.support import AGENT, APP, SECRET, TURN, Spans, factory, question


class Sink:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[DecisionCall] = []
        self.chunks_at_open: list[int] = []
        self.error = error

    def __call__(self, call: DecisionCall) -> None:
        self.calls.append(call)
        self.chunks_at_open.append(call.chunks)
        if self.error is not None:
            raise self.error


def decider(provider: Any, sink: Any = None, make: Any = None, seen: list[ProviderRequest] | None = None
            ) -> ModelDecider:  # fmt: skip
    return ModelDecider(provider, make or factory(seen=seen), clock=FakeClock(), timing=Spans(), on_call=sink)


def ask(provider: Any, sink: Any = None) -> tuple[Any, str]:
    return asyncio.run(ask_bounded(decider(provider, sink), question(), timeout_s=0.4))


def fake(*steps: Step) -> FakeProvider:
    return FakeProvider(steps, name="anthropic")


def test_one_record_per_streamed_request_opened_before_the_first_chunk() -> None:
    sink, seen = Sink(), []  # type: ignore[var-annotated]
    q = question()
    answer = asyncio.run(ask_bounded(decider(fake(Text("no_risk")), sink, seen=seen), q, timeout_s=0.4))
    assert answer == (DecisionAnswer.NO_RISK, "no_risk")
    (call,) = sink.calls
    assert sink.chunks_at_open == [0]
    (request,) = seen
    assert (call.agent, call.turn, call.action, call.app) == (AGENT, TURN, q.action_id, APP.bundle_id)
    assert (call.model, call.provider) == ("fake-decider", "anthropic")
    assert call.prompt_chars == len(request.system) + len(request.prompt)
    assert (call.chunks, call.out_chars, call.usage, call.done) == (1, len("no_risk"), None, True)


def test_no_record_for_an_unknown_template_or_a_bad_factory() -> None:
    sink = Sink()
    with pytest.raises(ValueError):
        odd = type("Odd", (), {"template": "nope.v9"})()
        asyncio.run(decider(fake(Text("ask")), sink).decide(odd))
    with pytest.raises(TypeError):
        asyncio.run(decider(fake(Text("ask")), sink, make=lambda q: "not a request").decide(question()))
    assert sink.calls == []


@pytest.mark.parametrize(
    "steps",
    [(Text("x" * 40),), (Text("no_risk"), Duplicate(0)), (Text("maybe"),), (Fail("down"),),
     (Text("no"), Fail("down"))],
)  # fmt: skip
def test_done_after_every_ending(steps: tuple[Step, ...]) -> None:
    sink = Sink()
    ask(fake(*steps), sink)
    (call,) = sink.calls
    assert call.done is True


def test_provider_error_is_marked() -> None:
    sink = Sink()
    assert ask(fake(Fail("down")), sink) == (None, "error")
    assert sink.calls[0].provider_error is True and sink.calls[0].chunks == 0
    sink = Sink()
    ask(fake(Text("no"), Fail("down")), sink)
    assert sink.calls[0].provider_error is True and sink.calls[0].chunks == 1


def test_usage_is_assigned_last_wins_never_summed() -> None:
    sink = Sink()
    ask(fake(Text("ask"), Report(Usage(100, 1)), Report(Usage(120, 2))), sink)
    assert sink.calls[0].usage == Usage(120, 2)


def test_a_duplicate_chunk_counts_once() -> None:
    sink = Sink()
    ask(fake(Text("no_risk"), Duplicate(0)), sink)  # malformed (bad seq), but the text is counted once
    assert (sink.calls[0].chunks, sink.calls[0].out_chars) == (1, len("no_risk"))


@pytest.mark.parametrize("error", [TypeError("x"), RuntimeError("y"), ValueError("z")])
def test_a_raising_sink_changes_nothing_and_the_record_is_still_done(error: Exception) -> None:
    sink = Sink(error)
    assert ask(fake(Text("deny")), sink) == ask(fake(Text("deny")))
    assert sink.calls[0].done is True


@pytest.mark.parametrize("text", ["no_risk", "ask", "deny", "maybe", "x" * 40])
def test_verdicts_and_spans_equal_with_and_without_a_sink(text: str) -> None:
    def run(sink: Any) -> tuple[Any, list[Any]]:
        spans = Spans()
        d = ModelDecider(fake(Text(text)), factory(), clock=FakeClock(), timing=spans, on_call=sink)
        verdict = asyncio.run(check_decision(d, question(), clock=FakeClock(), timing=spans))
        return verdict.answer, [(c["span"], c.get("outcome")) for c in spans.calls]

    assert run(None) == run(Sink()) == run(Sink(RuntimeError("boom")))


def test_no_text_in_the_record() -> None:
    sink = Sink()
    ask(fake(Text("ask")), sink)
    call = sink.calls[0]
    assert SECRET not in repr(call)
    for f in dataclasses.fields(call):
        value = getattr(call, f.name)
        assert SECRET not in str(value)
        if type(value) is str:
            assert value in ("fake-decider", "anthropic", APP.bundle_id)


# --- rev 2 item 3: timed-out and cancelled calls are done ---------------------------------------------


def run_timed(*steps: Step) -> DecisionCall:
    sink, timer = Sink(), FakeTimer()

    async def go() -> None:
        task = asyncio.ensure_future(
            ask_bounded(decider(fake(*steps), sink), question(), timeout_s=0.4, sleep=timer.sleep)
        )
        await settle()
        timer.advance(0.4)
        assert await task == (None, "timeout")

    asyncio.run(go())
    (call,) = sink.calls
    return call


def test_a_timeout_with_no_chunk_is_done() -> None:
    call = run_timed(Stall())
    assert (call.done, call.chunks, call.out_chars, call.provider_error) == (True, 0, 0, False)


def test_a_timeout_after_some_chunks_keeps_what_was_seen() -> None:
    call = run_timed(Text("no_"), Stall())
    assert (call.done, call.chunks, call.out_chars) == (True, 1, 3)


def test_a_caller_cancel_mid_check_is_done() -> None:
    sink, timer = Sink(), FakeTimer()

    async def go() -> None:
        task = asyncio.ensure_future(
            ask_bounded(decider(fake(Stall()), sink), question(), timeout_s=0.4, sleep=timer.sleep)
        )
        await settle()
        assert sink.calls and sink.calls[0].done is False
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert sink.calls[0].done is True
