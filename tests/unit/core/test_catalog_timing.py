"""F191 step 10: building the catalog from a 2,000-entry apps_result and resolving one name against it takes
<= 5 ms p95 (wall clock, 50 runs, the serial `timing` pass)."""

import statistics
import time

import pytest

from hc.core.catalog import AppCatalog
from hc.wire.apps import AppsResultBody

RUNS = 50
P95_MS = 5.0


def big_body() -> AppsResultBody:
    apps = [{"bundle_id": f"com.example.app{i:04d}", "name": f"Example App {i}",
             "pids": [1000 + i] if i % 3 else [], "installed": True} for i in range(2000)]  # fmt: skip
    return AppsResultBody.model_validate({"reply_to": "msg_0060apps", "status": "listed", "reason": None,
                                          "truncated": False, "apps": apps})  # fmt: skip


@pytest.mark.timing
def test_build_and_one_lookup_p95_under_5ms() -> None:
    body = big_body()
    times = []
    for _ in range(RUNS):
        start = time.perf_counter()
        catalog = AppCatalog.from_result(body)
        hits = catalog.named("example app 1999")
        times.append((time.perf_counter() - start) * 1000)
        assert len(hits) == 1
    p95 = statistics.quantiles(times, n=20)[18]
    print(f"catalog build + lookup p95 {p95:.2f} ms")
    assert p95 <= P95_MS
