"""F139: nearest-rank p50/p95 (the value at rank ceil(q x n)), best of N, the spread note and the load
warning."""

import pytest

from unit.bench import support  # noqa: F401  (bench/ on the path)

from launchbench import stats  # isort: skip


@pytest.mark.parametrize(
    ("values", "p50", "p95"),
    [([7.0], 7.0, 7.0), ([1.0, 3.0], 1.0, 3.0), ([float(i) for i in range(1, 21)], 10.0, 19.0),
     ([float(i) for i in range(1, 22)], 11.0, 20.0)],
)  # fmt: skip
def test_nearest_rank(values: list[float], p50: float, p95: float) -> None:
    got = stats.summary(list(reversed(values)))
    assert (got["p50_ms"], got["p95_ms"], got["n"]) == (p50, p95, len(values))
    assert (got["min_ms"], got["max_ms"]) == (min(values), max(values))


def test_summary_of_nothing_is_an_error() -> None:
    with pytest.raises(ValueError):
        stats.summary([])


def test_best_of_n_picks_the_lowest_p50_run_and_keeps_every_run_p50() -> None:
    runs = [[5.0, 6.0, 7.0], [1.0, 2.0, 30.0], [3.0, 4.0, 5.0]]
    best, p50s = stats.best_of(runs)
    assert best == [1.0, 2.0, 30.0] and p50s == [6.0, 2.0, 4.0]


def test_spread_note_over_one_and_a_quarter() -> None:
    assert stats.spread_note([10.0, 12.5]) is None
    assert stats.spread_note([10.0, 12.6, 11.0]) == "unstable: run p50s 10.00/12.60/11.00 ms"
    assert stats.spread_note([0.0, 0.0]) is None


@pytest.mark.parametrize(
    ("before", "after", "warn"), [(5.9, 1.0, False), (6.1, 1.0, True), (1.0, 6.1, True), (6.0, 6.0, False)]
)
def test_load_warning_above_three_quarters_per_core(before: float, after: float, warn: bool) -> None:
    line = stats.load_warning(before, after, 8)
    assert (line is not None) is warn
    if warn:
        top = max(before, after)
        assert line == (f"warning: machine under load (1-min load {top:.1f} on 8 cores); wall rows are not "
                        "comparable. Pause builds and re-run (launch.md R3).")  # fmt: skip


def test_load_warning_with_unknown_cores_never_warns() -> None:
    assert stats.load_warning(100.0, 100.0, None) is None
