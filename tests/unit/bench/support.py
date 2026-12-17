"""F139 test support: put bench/ on the path so `launch` and `launchbench` import, plus a fixed result."""

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parents[3]
BENCH = ROOT / "bench"
if str(BENCH) not in sys.path:
    sys.path.insert(0, str(BENCH))

ROW_IDS = (
    "ttft_cold_fake", "ttft_warm_fake", "ttft_cold_wall", "ttft_warm_wall", "stop_handled", "stop_drained",
    "dispatch_per_action", "step_overhead", "replay_first_run", "replay_run", "replay_model_calls",
)  # fmt: skip


def stats(p50: float, p95: float, n: int = 20) -> dict[str, Any]:
    return {"n": n, "p50_ms": p50, "p95_ms": p95, "min_ms": p50 - 1, "max_ms": p95 + 1}
