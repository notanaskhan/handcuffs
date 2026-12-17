"""F139 statistics: nearest-rank percentiles, best of N runs, spread and load warnings
(docs/sprints/F139.md)."""

import math
from typing import Any

SPREAD_LIMIT = 1.25  # highest run p50 over lowest, above which a wall row is marked unstable
LOAD_WARN_PER_CORE = 0.75


def percentile(ordered: list[float], q: float) -> float:
    """Nearest rank: the value at rank ceil(q x n) of the sorted samples (1-based)."""
    rank = max(1, math.ceil(q * len(ordered)))
    return ordered[rank - 1]


def summary(values: list[float]) -> dict[str, Any]:
    if not values:
        raise ValueError("no samples")
    ordered = sorted(float(v) for v in values)
    return {"n": len(ordered), "p50_ms": percentile(ordered, 0.5), "p95_ms": percentile(ordered, 0.95),
            "min_ms": ordered[0], "max_ms": ordered[-1]}  # fmt: skip


def best_of(runs: list[list[float]]) -> tuple[list[float], list[float]]:
    """The run with the lowest p50 (the first one on a tie), and every run's p50 in run order."""
    p50s = [summary(run)["p50_ms"] for run in runs]
    return runs[p50s.index(min(p50s))], p50s


def spread_note(p50s: list[float]) -> str | None:
    low, high = min(p50s), max(p50s)
    if high <= 0 or (low > 0 and high / low <= SPREAD_LIMIT):
        return None
    return "unstable: run p50s " + "/".join(f"{p:.2f}" for p in p50s) + " ms"


def load_warning(before: float, after: float, cores: int | None) -> str | None:
    if not cores:
        return None
    top = max(before, after)
    if top / cores <= LOAD_WARN_PER_CORE:
        return None
    return (f"warning: machine under load (1-min load {top:.1f} on {cores} cores); wall rows are not "
            "comparable. Pause builds and re-run (launch.md R3).")  # fmt: skip
