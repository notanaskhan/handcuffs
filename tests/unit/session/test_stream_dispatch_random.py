"""F066 randomised invariant (docs/sprints/F066.md § 4.4): 300 seeded schedules of chunk splits, delays, act
latencies, stops and stream failures. Per schedule: lines run as a strictly increasing prefix, one at a time,
never after a stop or a recorded failure; the trailing partial line only on a clean end; every exit closes."""

import asyncio
import random
from collections.abc import AsyncGenerator
from typing import Any

import pytest

from hc.providers.base import Chunk, ProviderError, ProviderRequest
from hc.session import run_cost, run_once
from hc.session.turn_feed import End, TurnFeed
from unit.session.run_support import new_session
from unit.session.stream_support import start

CANARY = "CANARY-f066-random-do-not-print"
POOL = ["tap e1", 'say "a"', "tap e7", 'say "b"']
SCHEDULES = 300


class Random:
    name = "fake"
    url_hash = None

    def __init__(self, rng: random.Random, text: str, ending: str) -> None:
        self.rng, self.text, self.ending = rng, text, ending
        self.closed = False

    async def stream(self, _request: ProviderRequest) -> AsyncGenerator[Chunk]:
        try:
            cuts = sorted(
                self.rng.sample(range(1, len(self.text)), k=min(len(self.text) - 1, self.rng.randint(0, 6)))
            )
            pieces = [self.text[a:b] for a, b in zip([0, *cuts], [*cuts, len(self.text)], strict=True)]
            for seq, piece in enumerate(pieces):
                if self.rng.random() < 0.3:
                    await asyncio.sleep(self.rng.choice((0, 0.001)))
                yield Chunk(seq, piece)
            if self.ending == "provider":
                raise ProviderError(f"boom {CANARY}")
            if self.ending == "truncated":
                yield Chunk(len(pieces), "", truncated=True)
        finally:
            self.closed = True


async def one(seed: int, monkeypatch: pytest.MonkeyPatch) -> None:
    rng = random.Random(seed)
    count = rng.randint(1, 5)
    texts = [rng.choice(POOL) for _ in range(count)]
    tail = rng.random() < 0.4  # a last line with no newline
    body = "".join(f"{t}\n" for t in texts) + ('say "tail"' if tail else "")
    ending = rng.choice(("ok", "ok", "provider", "truncated"))
    feeds: list[TurnFeed] = []
    priced: list[object] = []

    class Seen(TurnFeed):
        def __init__(self, *a: Any, **k: Any) -> None:
            super().__init__(*a, **k)
            feeds.append(self)

    real_record = run_cost.record
    monkeypatch.setattr(run_once, "TurnFeed", Seen)
    monkeypatch.setattr(run_cost, "record", lambda *a: (priced.append(a), real_record(*a)))
    session = new_session()
    real_submit = session.submit
    state = {"inflight": 0}
    submitted: list[int] = []

    async def submit(action: Any) -> Any:
        assert state["inflight"] == 0, f"seed {seed}: two lines in flight"
        assert not session.stopped, f"seed {seed}: a submit after the stop"
        assert feeds[-1].end in (None, End.OK), f"seed {seed}: a submit after a recorded failure"
        submitted.append(action.line_no)
        state["inflight"] += 1
        try:
            if rng.random() < 0.5:
                await asyncio.sleep(rng.choice((0, 0.001)))
            return await real_submit(action)
        finally:
            state["inflight"] -= 1

    session.submit = submit  # type: ignore[method-assign]
    provider = Random(rng, body, ending)
    r = start(provider, session=session)
    if rng.random() < 0.3:
        asyncio.get_running_loop().call_later(
            rng.choice((0, 0.001, 0.002)), session.stop_switch.stop, "gesture"
        )
    await r.outcome()
    total = count + (1 if tail else 0)
    assert submitted == list(range(1, len(submitted) + 1)), f"seed {seed}: {submitted}"
    assert len(submitted) <= total
    if tail and len(submitted) == total:
        assert ending == "ok" and feeds[-1].end is End.OK, (
            f"seed {seed}: the partial line ran without a clean end"
        )
    if ending == "ok" and not session.stopped:
        assert len(submitted) == total, f"seed {seed}: a clean turn ran {submitted} of {total}"
    if not feeds:  # stopped before the planner was asked: nothing ran, nothing to price
        assert session.stopped and submitted == [] and priced == [], f"seed {seed}"
        return
    feed = feeds[-1]
    assert provider.closed and feed.closed, f"seed {seed}"
    assert session.ledger.accept(feed.turn, 999, "x") is False, f"seed {seed}"
    assert len(priced) == 1, f"seed {seed}: priced {len(priced)} times"
    assert CANARY not in "\n".join(r.out + r.err), f"seed {seed}"


@pytest.mark.asyncio
async def test_random_schedules_keep_the_invariants(monkeypatch: pytest.MonkeyPatch) -> None:
    for seed in range(SCHEDULES):
        with monkeypatch.context() as patch:
            await one(seed, patch)
