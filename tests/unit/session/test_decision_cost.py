"""F151: decisions-model calls booked into the session's cost meter, off the gate path.

docs/sprints/F151.md sections 2-6 and rev 2 items 2-3, optional b. Offline: hand-made DecisionCall records,
the real ModelDecider over FakeProvider on a fake timer, an injected price table and in-memory spans.
"""

import asyncio
import datetime
import json
import math
from decimal import Decimal
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import ActionId, AgentId, TurnId
from hc.decide.calls import DecisionCall
from hc.decide.check import ask_bounded
from hc.decide.model import ModelDecider
from hc.providers.fake import Report, Stall, Text
from hc.session import decision_cost
from hc.session.decision_cost import MAX_PENDING, DecisionCalls, flush
from hc.session.decisions_wiring import request_factory
from hc.telemetry.cost import CostMeter
from hc.telemetry.prices import load_prices
from hc.telemetry.usage import Usage
from unit.decide.check_support import CountingProvider, FakeTimer, settle
from unit.decide.support import question
from unit.session.run_support import Spans

MODEL = "claude-sonnet-5-5"
A, B = AgentId("agt_a"), AgentId("agt_b")
TODAY = datetime.date(2026, 1, 1)


def table() -> Any:
    raw = json.dumps({"about": "t", "currency": "USD", "unit": "per_1m_tokens", "rows": [
        {"provider": "anthropic", "model": MODEL, "input": "2", "output": "10", "max_input_tokens": None,
         "valid_from": None, "valid_until": None, "checked": "2025-12-01",
         "source": "https://platform.claude.com/docs/en/about-claude/pricing"}]})  # fmt: skip
    got = load_prices(TODAY, raw=raw)
    assert got.available
    return got


def record(agent: AgentId = A, *, model: str = MODEL, provider: str = "anthropic", done: bool = True,
           usage: Any = None, out_chars: int = 0, chunks: int = 0, prompt_chars: int = 300,
           **kw: Any) -> DecisionCall:  # fmt: skip
    return DecisionCall(agent=agent, turn=TurnId("trn_x"), action=ActionId("act_x"), app="com.apple.Notes",
                        model=model, provider=provider, prompt_chars=prompt_chars, usage=usage,
                        out_chars=out_chars, chunks=chunks, done=done, **kw)  # fmt: skip


class Book:
    def __init__(self, custom_host: bool = False) -> None:
        self.calls = DecisionCalls(custom_host=custom_host)
        self.meter = CostMeter(table())
        self.spans = Spans()

    def open(self, *records: DecisionCall) -> Book:
        for r in records:
            self.calls.open(r)
        return self

    def flush(self, final: bool = False) -> Book:
        flush(self.calls, self.meter, timing=self.spans, clock=FakeClock(date=TODAY), final=final)
        return self

    def costs(self) -> list[dict[str, Any]]:
        return [row for row in self.spans.rows if row["span"] == "decision_cost"]

    def line(self) -> str:
        return self.meter.summary(TODAY)[0]


def test_a_priced_call_with_usage_is_booked_for_its_agent_as_decisions() -> None:
    b = Book().open(record(usage=Usage(100, 2), chunks=2)).flush()
    assert b.meter.per_job() == {"decisions": Decimal("0.00022")}
    (span,) = b.costs()
    counts = span["cost"]
    assert (counts.in_tokens, counts.out_tokens, counts.approx, counts.cost_musd) == (100, 2, False, 220)
    ids = (span["agent"], span["turn"], span["action"], span["ms"])
    assert ids == (A, TurnId("trn_x"), ActionId("act_x"), 0)
    assert (span["model"], span["provider"], span["app"]) == (MODEL, "anthropic", "com.apple.Notes")
    assert b.calls.pending == []


def test_no_usage_is_approximate_from_lengths() -> None:
    b = Book().open(record(prompt_chars=301, out_chars=7, chunks=1)).flush()
    counts = b.costs()[0]["cost"]
    assert (counts.in_tokens, counts.out_tokens, counts.approx) == (101, 3, True)
    assert b.line().endswith("tokens approximate")


def test_a_usage_that_is_not_a_usage_is_ignored() -> None:
    b = Book().open(record(usage=(100, 2), prompt_chars=30, out_chars=3, chunks=1)).flush()
    counts = b.costs()[0]["cost"]
    assert (counts.in_tokens, counts.out_tokens, counts.approx) == (10, 1, True)


def test_two_agents_land_on_their_own_agent() -> None:
    b = Book().open(record(A, usage=Usage(100, 2)), record(B, usage=Usage(200, 4))).flush()
    assert b.meter.per_agent() == {A: Decimal("0.00022"), B: Decimal("0.00044")}


def test_not_sent_is_never_priced() -> None:
    b = Book().open(record(not_sent=True)).flush()
    assert b.costs() == [] and b.meter.per_job() == {}


def test_provider_error_before_any_chunk_is_maybe_unbilled() -> None:
    b = Book().open(record(provider_error=True)).flush()
    assert "the request may not have been billed" in b.line() and "$0" not in b.line()
    assert "cost_musd" not in b.costs()[0]["cost"].fields()
    b = Book().open(record(provider_error=True, chunks=1, out_chars=2)).flush()
    assert b.meter.total() is not None


@pytest.mark.parametrize(
    ("kw", "custom"),
    [({"model": "claude-x"}, False), ({"provider": "ollama", "model": "llama4"}, False), ({}, True)],
)  # fmt: skip
def test_unknown_stays_unknown_never_zero(kw: dict[str, Any], custom: bool) -> None:
    b = Book(custom_host=custom).open(record(usage=Usage(100, 2), **kw)).flush()
    assert b.meter.total() is None and "$0" not in b.line()
    assert "cost_musd" not in b.costs()[0]["cost"].fields()


# --- rev 2 item 2: not-done records stay pending until they finish, or until the final flush ----------


def test_a_flush_while_a_check_is_in_flight_leaves_it_pending_then_books_it_once() -> None:
    r = record(done=False, usage=Usage(100, 2))
    b = Book().open(r).flush()
    assert b.calls.pending == [r] and b.costs() == [] and b.meter.per_job() == {}
    r.done = True
    b.flush()
    assert len(b.costs()) == 1 and b.calls.pending == []
    b.flush()
    assert len(b.costs()) == 1 and b.meter.per_job() == {"decisions": Decimal("0.00022")}


def test_only_the_final_flush_books_a_still_running_call_as_unfinished() -> None:
    r = record(done=False)
    b = Book().open(r).flush(final=True)
    assert b.line() == "cost estimate (session): unknown — decisions: a decision call was still running"
    r.done = True  # it ends later: never booked again
    b.flush().flush(final=True)
    assert len(b.costs()) == 1


def test_overflow_has_its_own_reason() -> None:
    b = Book().open(*(record(usage=Usage(100, 2)) for _ in range(MAX_PENDING + 1)))
    assert len(b.calls.pending) == MAX_PENDING
    b.flush()
    assert len(b.costs()) == MAX_PENDING
    assert b.line() == (
        "cost estimate (session): unknown (priced part ~$0.056) — decisions: too many decision calls to count"
    )


def test_open_takes_only_a_decision_call() -> None:
    calls = DecisionCalls()
    calls.open("not a call")  # type: ignore[arg-type]
    assert calls.pending == []


# --- rev 2 item 3: timed-out and cancelled calls, through the real ModelDecider -----------------------


def timed(*steps: Any) -> tuple[Book, list[Any]]:
    b, timer, seen = Book(), FakeTimer(), []  # type: ignore[var-annotated]
    provider = CountingProvider(list(steps), name="anthropic")
    make = request_factory("0123456789ab", MODEL)

    def recorded(q: Any) -> Any:
        seen.append(make(q))
        return seen[-1]

    d = ModelDecider(provider, recorded, clock=timer.clock, timing=Spans(), on_call=b.calls.open)

    async def go() -> None:
        task = asyncio.ensure_future(ask_bounded(d, question(), timeout_s=0.4, sleep=timer.sleep))
        await settle()
        timer.advance(0.4)
        assert await task == (None, "timeout")

    asyncio.run(go())
    return b.flush(), seen


def test_a_timeout_with_no_chunk_is_priced_input_only_and_approximate() -> None:
    b, (request,) = timed(Stall())
    counts = b.costs()[0]["cost"]
    want_in = math.ceil((len(request.system) + len(request.prompt)) / 3)
    assert (counts.in_tokens, counts.out_tokens, counts.approx) == (want_in, 0, True)
    assert counts.cost_musd == want_in * 2


def test_a_timeout_after_some_chunks_counts_their_text() -> None:
    b, _ = timed(Text("no_"), Stall())
    assert b.costs()[0]["cost"].out_tokens == 1


def test_a_stop_mid_check_is_booked_exactly_once() -> None:
    b, timer = Book(), FakeTimer()
    d = ModelDecider(CountingProvider([Stall()], name="anthropic"), request_factory("0123456789ab", MODEL),
                     clock=timer.clock,
                     timing=Spans(), on_call=b.calls.open)  # fmt: skip

    async def go() -> None:
        task = asyncio.ensure_future(ask_bounded(d, question(), timeout_s=0.4, sleep=timer.sleep))
        await settle()
        b.flush()  # in flight: stays pending
        assert b.costs() == [] and len(b.calls.pending) == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    b.flush().flush().flush(final=True)
    assert len(b.costs()) == 1 and b.costs()[0]["cost"].approx is True


def test_usage_reported_by_the_decisions_provider_is_used() -> None:
    b, _ = timed(Text("no_"), Report(Usage(90, 3)), Stall())
    counts = b.costs()[0]["cost"]
    assert (counts.in_tokens, counts.out_tokens, counts.approx) == (90, 3, False)


# --- section 6: a cost failure never breaks anything ---------------------------------------------------


@pytest.mark.parametrize("target", ["estimate", "add", "span", "unknown"])
def test_a_raising_cost_step_never_raises_out_of_flush(monkeypatch: pytest.MonkeyPatch, target: str) -> None:
    def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("cost broke")

    b = Book()
    if target == "estimate":
        monkeypatch.setattr(decision_cost.cost, "estimate", boom)
    elif target == "add":
        monkeypatch.setattr(b.meter, "add", boom)
    elif target == "span":
        monkeypatch.setattr(b.spans, "span", boom)
    else:
        monkeypatch.setattr(decision_cost.cost, "unknown", boom)
    b.open(record(usage=Usage(100, 2)), record(provider_error=True)).flush()
    assert b.calls.pending == []
    if target == "estimate":
        assert b.meter.total() is None  # a failed estimate makes the total unknown, never short


def test_a_failed_estimate_is_booked_as_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(decision_cost.cost, "estimate", None)
    b = Book().open(record(usage=Usage(100, 2))).flush()
    assert b.line() == "cost estimate (session): unknown — decisions: the estimate failed for a turn"
    assert b.costs() == []  # no made-up span
