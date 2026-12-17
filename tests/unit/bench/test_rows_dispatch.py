"""F139 dispatch row: the planner path in Rehearsal, gate per action, no act, (t10 - t0) / 10."""

import asyncio
from collections.abc import Callable

from unit.bench.support import ROOT  # noqa: F401  (bench/ on the path)

from launchbench import rows_dispatch  # isort: skip


def scripted(*ns: int) -> Callable[[], int]:
    values = iter(ns)
    return lambda: next(values)


def test_counts_every_action_through_the_gate_and_sends_no_act() -> None:
    got = asyncio.run(rows_dispatch.measure(samples=2, runs=1))["dispatch_per_action"]
    assert got["counts"] == {"pairs": 2, "actions_per_turn": 10, "planned": 20, "acts": 0, "gates": 20,
                             "failed_turns": 0}  # fmt: skip
    assert got["n"] == 2 and got["note"].startswith(
        "(t10 - t0) / 10; gate + dispatch only, not the F068 loop"
    )


def test_per_action_value_is_the_difference_over_ten() -> None:
    # base turn 1_000_000 ns, full turn 21_000_000 ns -> (21 - 1) ms / 10 = 2.0 ms
    timer = scripted(0, 1_000_000, 0, 21_000_000)
    ms, _ = asyncio.run(rows_dispatch.pair(timer))
    assert ms == 2.0


def test_a_negative_difference_is_reported_as_is() -> None:
    timer = scripted(0, 5_000_000, 0, 4_000_000)
    got = asyncio.run(rows_dispatch.measure(samples=1, runs=1, timer=timer))["dispatch_per_action"]
    assert got["p50_ms"] == -0.1
    assert "negative: noise exceeds the signal" in got["note"]
