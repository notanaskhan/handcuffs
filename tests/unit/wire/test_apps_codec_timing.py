"""F191 Rev 1 R14: `codec.parse` of the worst-case `apps_result` line (2,000 entries, 255-character bundle
ids, 128 escaped U+0001 names, 16 pids each; about 2.5 MB) stays <= 150 ms p95 over 10 runs (serial pass)."""

import statistics
import time

import pytest

from hc.wire import codec
from unit.wire.apps_worst import worst_case_line

RUNS = 10
P95_MS = 150.0


@pytest.mark.timing
def test_worst_case_parse_p95() -> None:
    line = worst_case_line()
    times = []
    for _ in range(RUNS):
        start = time.perf_counter()
        message = codec.parse(line)
        times.append((time.perf_counter() - start) * 1000)
        assert isinstance(message, codec.AppsResult)
    p95 = statistics.quantiles(times, n=20)[18] if len(times) > 1 else times[0]
    print(f"worst-case apps_result parse p95 {p95:.1f} ms, {len(line)} bytes")
    assert p95 <= P95_MS
