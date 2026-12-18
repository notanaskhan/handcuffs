"""F116: the running cost estimate in `hc run` (docs/sprints/F116.md section 4, rev 2 items 6, 8, 9, 10).

Offline: FakeProvider with scripted usage and an injected price table; no network, no real provider.
"""

import asyncio
import datetime
import json
import math
from collections.abc import AsyncGenerator
from typing import Any

import pytest

from hc.providers.base import Chunk, ProviderRequest
from hc.providers.fake import Duplicate, Fail, FakeProvider, Report, Text
from hc.session import run_text as text
from hc.telemetry import cost
from hc.telemetry.cost import CostMeter
from hc.telemetry.prices import load_prices
from hc.telemetry.usage import Usage
from unit.session.run_support import CANARY, Spans, Turn, new_session, turn

WHO = "[cli · Notes]"
MODEL = "claude-sonnet-5-5"
LINE = "tap e1\n"
PARTIAL = "tap e1"  # F066: no newline, so a failure after it leaves zero lines run (one exact form)


def priced_session() -> Any:
    session = new_session()
    raw = json.dumps({"about": "t", "currency": "USD", "unit": "per_1m_tokens", "rows": [
        {"provider": "anthropic", "model": MODEL, "input": "2", "output": "10", "max_input_tokens": None,
         "valid_from": None, "valid_until": None, "checked": "2025-12-01",
         "source": "https://platform.claude.com/docs/en/about-claude/pricing"}]})  # fmt: skip
    table = load_prices(datetime.date(2026, 1, 1), raw=raw)  # the FakeClock's date
    assert table.available
    session.cost = CostMeter(table)
    return session


def fake(*steps: Any) -> FakeProvider:
    return FakeProvider(list(steps), name="anthropic")


async def run(*steps: Any, provider: Any = None, **kw: Any) -> Turn:
    session = kw.pop("session", None) or priced_session()
    return await turn(provider or fake(*steps), session=session, model=MODEL,
                      **kw)  # fmt: skip


def cost_spans(t: Turn) -> list[dict[str, Any]]:
    return [row for row in t.spans.rows if row["span"] == "cost"]


def cost_lines(t: Turn) -> list[str]:
    return [line for line in t.out if "cost estimate" in line]


def others(t: Turn) -> list[str]:
    return [
        line
        for line in t.humans() + t.err
        if "cost estimate" not in line and not line.startswith("note: the")
    ]


@pytest.mark.asyncio
async def test_ok_turn_with_provider_usage_records_span_and_prints_line_after_timing() -> None:
    t = await run(Text(LINE), Report(Usage(1234, 567)))
    assert t.code == 0, t.text()
    (span,) = cost_spans(t)
    counts = span["cost"]
    assert (counts.in_tokens, counts.out_tokens, counts.approx, counts.cost_musd) == (1234, 567, False, 8138)
    assert counts.prices_date == 20251201 and span["ms"] == 0
    assert span["agent"] == "agt_cli" and span["app"] == "com.apple.Notes" and span["model"] == MODEL
    assert span["provider"] == "anthropic" and span["turn"] is not None
    (line,) = cost_lines(t)
    assert (
        line == f"{WHO} cost estimate (session): ~$0.008 · prices as of 2025-12-01 · tokens provider-reported"
    )
    humans = t.humans()
    assert humans.index(line) == len(humans) - 1 and "timing:" in humans[-2]


@pytest.mark.asyncio
async def test_no_usage_falls_back_to_est_tokens_and_is_labelled_approximate() -> None:
    t = await run(Text(LINE))
    (span,) = cost_spans(t)
    (prompt,) = [row for row in t.spans.rows if row["span"] == "prompt"]
    counts = span["cost"]
    assert counts.approx is True
    assert counts.in_tokens == prompt["est_tokens"] and counts.out_tokens == math.ceil(len(LINE) / 3)
    assert cost_lines(t)[0].endswith("· tokens approximate")


@pytest.mark.asyncio
async def test_usage_is_assigned_not_added() -> None:
    dup = await run(Text(LINE), Report(Usage(100, 10)), Duplicate(1))
    assert cost_spans(dup)[0]["cost"].in_tokens == 100
    two = await run(Text(LINE), Report(Usage(100, 10)), Report(Usage(300, 30)))
    counts = cost_spans(two)[0]["cost"]
    assert (counts.in_tokens, counts.out_tokens) == (300, 30)


@pytest.mark.asyncio
async def test_provider_error_discard_still_records_and_prints_after_the_discard_line() -> None:
    t = await run(Text(PARTIAL), Report(Usage(50, 5)), Fail("boom"))
    assert t.code == text.EXIT_TURN
    (span,) = cost_spans(t)
    assert span["cost"].in_tokens == 50 and span["cost"].approx is False
    assert any(text.DISCARD_PROVIDER in line for line in t.err)
    assert len(cost_lines(t)) == 1


class Truncating:
    name = "anthropic"

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        yield Chunk(0, PARTIAL)
        yield Chunk(1, "", truncated=True, usage=Usage(77, 1024))


@pytest.mark.asyncio
async def test_truncated_turn_records_its_usage_and_prints_the_line() -> None:
    t = await run(provider=Truncating())
    assert t.code == text.EXIT_TURN and any(text.DISCARD_TRUNCATED in line for line in t.err)
    (span,) = cost_spans(t)
    assert (span["cost"].in_tokens, span["cost"].out_tokens) == (77, 1024)
    assert len(cost_lines(t)) == 1


@pytest.mark.asyncio
async def test_cancellation_mid_stream_records_the_span_but_prints_no_line() -> None:
    session = priced_session()
    started = asyncio.Event()

    class Stalling:
        name = "anthropic"

        async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
            yield Chunk(0, LINE)
            started.set()
            await asyncio.Event().wait()
            yield Chunk(1, "")

    spans = Spans()
    task = asyncio.ensure_future(turn(Stalling(), session=session, model=MODEL, spans=spans))
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    (span,) = [row for row in spans.rows if row["span"] == "cost"]
    assert span["cost"].approx is True and span["cost"].out_tokens == math.ceil(len(LINE) / 3)
    assert not [line for line in session.printed if "cost estimate" in line]
    assert session.cost.total() is not None


@pytest.mark.asyncio
async def test_custom_host_route_is_unknown() -> None:
    t = await run(Text(LINE), Report(Usage(10, 1)), custom_host=True)
    assert cost_lines(t) == [
        f"{WHO} cost estimate (session): unknown — custom host (its price isn't in the table)"
    ]
    assert cost_spans(t)[0]["cost"].cost_musd is None


@pytest.mark.asyncio
async def test_unknown_model_is_unknown_not_zero() -> None:
    t = await turn(fake(Text(LINE), Report(Usage(10, 1))), session=priced_session(), model="claude-x")
    (line,) = cost_lines(t)
    assert "unknown" in line and "$0" not in line
    assert cost_spans(t)[0]["cost"].cost_musd is None


@pytest.mark.asyncio
async def test_the_shipped_session_meter_knows_the_fake_provider_is_unpriced() -> None:
    t = await turn([Text(LINE)])
    (line,) = cost_lines(t)
    assert "unknown" in line and "estimate" in line


@pytest.mark.asyncio
async def test_stale_table_note_goes_to_stderr_once() -> None:
    session = priced_session()  # checked 2025-12-01, FakeClock today 2026-01-01: 31 days
    first = await run(Text(LINE), session=session)
    second = await run(Text(LINE), session=session)
    note = "note: the price table is from 2025-12-01 (31 days old); real prices may differ."
    assert note in first.err and note not in second.err
    assert cost_lines(second)[0].startswith(f"{WHO} cost estimate (session): ~$")


@pytest.mark.asyncio
async def test_task_canary_never_reaches_cost_output() -> None:
    t = await run(Text(LINE), task=f"note {CANARY}")
    assert all(CANARY not in line for line in cost_lines(t))
    assert CANARY not in repr(cost_spans(t))


# --- cost never breaks a run (rev 2 item 8) ---------------------------------------------------------------


def _boom(*_: Any, **__: Any) -> Any:
    raise RuntimeError("cost failure")


class CostRaising(Spans):
    def span(self, **fields: Any) -> None:
        if fields.get("span") == "cost":
            raise RuntimeError("span failure")
        super().span(**fields)


@pytest.mark.asyncio
@pytest.mark.parametrize("breakage", ["meter", "estimate", "summary", "span"])
async def test_a_raising_cost_path_changes_nothing_else(breakage: str, monkeypatch: Any) -> None:
    clean = await run(Text(LINE), Report(Usage(10, 1)))
    kw: dict[str, Any] = {}
    if breakage == "meter":
        monkeypatch.setattr(CostMeter, "add", _boom)
    elif breakage == "estimate":
        monkeypatch.setattr(cost, "estimate", _boom)
    elif breakage == "summary":
        monkeypatch.setattr(CostMeter, "summary", _boom)
    else:
        kw["spans"] = CostRaising()
    broken = await run(Text(LINE), Report(Usage(10, 1)), **kw)
    assert broken.code == clean.code == 0
    assert others(broken) == others(clean)
    assert [e["verb"] for e in broken.events] == [e["verb"] for e in clean.events]


@pytest.mark.asyncio
async def test_a_failed_estimate_makes_the_session_total_unknown(monkeypatch: Any) -> None:
    """Security LOW 5: a turn whose estimate failed is never silently left out of the total."""
    session = priced_session()
    await run(Text(LINE), Report(Usage(10, 1)), session=session)
    assert session.cost.total() is not None
    monkeypatch.setattr(cost, "estimate", _boom)
    t = await run(Text(LINE), Report(Usage(10, 1)), session=session)
    assert t.code == 0 and session.cost.total() is None
    line = cost_lines(t)[-1]  # the session's printed lines hold both turns
    assert "unknown (priced part < $0.001)" in line  # 10 in + 1 out tokens at 2/10 per 1M
    assert "the estimate failed for a turn" in line
    assert cost_spans(t) == []  # no made-up counts in the timing log


@pytest.mark.asyncio
async def test_provider_error_before_any_chunk_is_unknown_not_approximate() -> None:
    """Evaluator note: a refused connection may not have been billed, so it gets no approximate price."""
    t = await run(Fail("connection refused"))
    assert t.code == text.EXIT_TURN
    (line,) = cost_lines(t)
    assert line == f"{WHO} cost estimate (session): unknown — the request may not have been billed"
    (span,) = cost_spans(t)
    assert span["cost"].cost_musd is None and span["cost"].prices_date is None
    assert t.session.cost.total() is None


@pytest.mark.asyncio
async def test_provider_error_after_a_chunk_is_still_priced() -> None:
    t = await run(Text(PARTIAL), Fail("boom"))
    assert cost_spans(t)[0]["cost"].cost_musd is not None


@pytest.mark.asyncio
async def test_a_vision_refusal_sent_nothing_so_nothing_is_priced(monkeypatch: Any) -> None:
    """F089 refuses a vision request before anything is sent: no cost span, nothing added to the meter."""
    import hc.session.turn_feed as turn_feed  # F066: the turn's reader calls stream_turn
    from hc.providers import capabilities

    def refuse(*_: Any, **__: Any) -> Any:
        raise capabilities.VisionRefused(job=None, provider="anthropic", model=MODEL, source="unknown")

    monkeypatch.setattr(turn_feed, "stream_turn", refuse)
    t = await run(Text(LINE))
    assert t.code == 16
    assert cost_spans(t) == [] and cost_lines(t) == []
    line, _ = t.session.cost.summary(datetime.date(2026, 1, 1))
    assert line == "cost estimate (session): no model calls yet"
