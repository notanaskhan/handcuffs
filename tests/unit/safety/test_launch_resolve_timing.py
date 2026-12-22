"""F192 Rev 1 R11 (§ 3.2 row 8): on a 2,000-entry catalog, warm, one launch's `Gate.decide` plus the
dispatcher's line and act body takes p95 <= 15 ms; `resolve` alone p95 <= 2 ms; the first call on a new
snapshot (skeleton cache) <= 60 ms; `confusables.load()` <= 100 ms. Wall clock, the serial `timing` pass."""

import asyncio
import statistics
import time

import pytest

import hc.safety.confusables as confusables
from hc.act import dispatcher
from hc.safety.gate import Gate
from hc.safety.hard_deny import launch_resolution
from hc.safety.stages import default_stages
from hc.safety.ticket_body import act_body
from unit.safety.launch_support import ROWS, Entry, catalog, ctx, launch
from unit.safety.ticket_support import Table

pytestmark = pytest.mark.timing
RUNS = 60


def big() -> object:
    rows = [Entry(f"com.example.app{i:04d}", f"Example App {i}", (1000 + i,) if i % 3 else ())
            for i in range(2000 - len(ROWS))]  # fmt: skip
    return catalog(*ROWS, *rows)


def p95(times: list[float]) -> float:
    return statistics.quantiles(times, n=20)[18]


def test_load_under_100ms() -> None:
    confusables.load.cache_clear()
    start = time.perf_counter()
    confusables.load()
    ms = (time.perf_counter() - start) * 1000
    print(f"confusables.load {ms:.1f} ms")
    assert ms <= 100


def test_first_call_and_resolve() -> None:
    context = ctx(big())  # type: ignore[arg-type]
    action = launch("Example App 1234")  # not a pinned name: the look-alike table is built on this call
    start = time.perf_counter()
    first = launch_resolution(action, context)
    first_ms = (time.perf_counter() - start) * 1000
    times = []
    for _ in range(RUNS):
        start = time.perf_counter()
        launch_resolution(action, context)
        times.append((time.perf_counter() - start) * 1000)
    print(f"resolve first {first_ms:.2f} ms, warm p95 {p95(times):.3f} ms")
    assert first.app is not None and first_ms <= 60 and p95(times) <= 2


def test_decide_line_and_body_per_launch() -> None:
    context = ctx(big(), resolver=Table())  # type: ignore[arg-type]
    gate = Gate(default_stages())
    action = launch("Example App 1234")
    asyncio.run(gate.decide(action, context))  # warm the snapshot's look-alike table
    times = []
    for _ in range(RUNS):
        start = time.perf_counter()
        decision = asyncio.run(gate.decide(action, context))
        dispatcher._human(action, context, frozenset())
        assert act_body(decision, action, context) is not None
        times.append((time.perf_counter() - start) * 1000)
    print(f"decide + line + body p95 {p95(times):.2f} ms")
    assert p95(times) <= 15
