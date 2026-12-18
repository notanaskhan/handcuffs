"""F066 L3 (docs/sprints/F066.md § 2): the reader -> consumer hand-off is fast. Wall clock, so it is marked
`timing` (run in the serial pass, ADR 0029)."""

import asyncio
import time
from collections.abc import AsyncGenerator

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import AgentId, TurnId
from hc.core.refs import AppRef
from hc.lang.dedupe import DispatchLedger
from hc.providers.base import Chunk, ProviderRequest
from hc.session.turn_feed import End, TurnFeed
from unit.session.run_support import Spans

LINES = 200
P95_MS = 2.0


class Stamped:
    """Yields one line per chunk, stamping the wall clock as each chunk leaves the provider."""

    name = "fake"
    url_hash = None

    def __init__(self) -> None:
        self.stamps: list[int] = []

    async def stream(self, _request: ProviderRequest) -> AsyncGenerator[Chunk]:
        for i in range(LINES):
            await asyncio.sleep(0.0005)
            self.stamps.append(time.perf_counter_ns())
            yield Chunk(i, f"tap e{i}\n")


@pytest.mark.timing
@pytest.mark.asyncio
async def test_the_hand_off_p95_is_under_2_ms() -> None:
    provider = Stamped()
    request = ProviderRequest(agent=AgentId("agt_cli"), turn=TurnId.new(),
                              app=AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes"),
                              model="fake-model",
                              system="s", prompt="p", max_output_tokens=1024)  # fmt: skip
    feed = TurnFeed(provider, request, ledger=DispatchLedger(), clock=FakeClock(), timing=Spans(),
                    record=lambda _t: None, first_chunk_timeout_s=5.0, idle_timeout_s=5.0)  # fmt: skip
    feed.start()
    taken: list[int] = []
    while not isinstance(await feed.next(), End):
        taken.append(time.perf_counter_ns())
    await feed.aclose()
    assert len(taken) == LINES
    waits = sorted((t - s) / 1e6 for s, t in zip(provider.stamps, taken, strict=True))
    p95 = waits[int(len(waits) * 0.95) - 1]
    assert p95 <= P95_MS, f"hand-off p95 {p95:.3f} ms (p50 {waits[len(waits) // 2]:.3f} ms)"
