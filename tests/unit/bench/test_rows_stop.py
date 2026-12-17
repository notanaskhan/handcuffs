"""F139 stop rows: the router's own stop span, the unwind, and nothing after the stop."""

import asyncio
from collections.abc import AsyncGenerator
from typing import Any

import pytest

from hc.providers.base import Chunk, ProviderRequest
from unit.bench.support import ROOT  # noqa: F401  (bench/ on the path)

from launchbench import rows_stop  # isort: skip


class YieldsAfterStop:
    """Sabotage: catches the stop's cancellation and yields one more line, so a chunk lands after the stop."""

    name = "fake"
    url_hash = None

    def __init__(self) -> None:
        self.pulls = 0
        self.waiting = False
        self.closed = False

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        try:
            self.pulls += 1
            yield Chunk(0, 'say "working"\n')
            self.waiting = True
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                self.pulls += 1
                yield Chunk(1, 'say "after the stop"\n')
        finally:
            self.closed = True


def measure(**kw: Any) -> dict[str, dict[str, Any]]:
    return asyncio.run(rows_stop.measure(samples=3, runs=1, **kw))


def test_stop_rows_use_the_router_span_and_nothing_runs_after_the_stop() -> None:
    got = measure()
    handled, drained = got["stop_handled"], got["stop_drained"]
    assert handled["n"] == drained["n"] == 3 and handled["p50_ms"] >= 0 and drained["p50_ms"] >= 0
    assert handled["counts"] == {"chunks_after_stop": 0, "events_after_stop": 0, "running_after": 0,
                                 "closed": 3, "acts": 0, "samples": 3}  # fmt: skip
    assert handled["note"].startswith("router's own stop span; brain side only")
    assert drained["note"].startswith("stop received → turn unwound; brain side only")


@pytest.mark.asyncio
async def test_stop_handled_is_the_spans_own_number(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[float] = []
    real = rows_stop.Spans.span

    def span(self: Any, **fields: Any) -> None:
        if fields.get("span") == "stop":
            seen.append(fields["ms"])
        real(self, **fields)

    monkeypatch.setattr(rows_stop.Spans, "span", span)
    sample = await rows_stop.one()
    assert seen == [sample["handled_ms"]]


def test_a_chunk_after_the_stop_is_counted() -> None:
    got = measure(make_provider=YieldsAfterStop)
    assert got["stop_handled"]["counts"]["chunks_after_stop"] >= 1
