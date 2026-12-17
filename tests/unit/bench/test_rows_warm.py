"""F139 warm vs cold (feature steps 2 and 3, F090's bench step): pool-issued clients over the in-process
Unix-socket server with a synthetic connect delay; warm p50 < cold p50; two fake runs agree within 5%."""

import asyncio
from pathlib import Path

from unit.bench.support import ROOT  # noqa: F401  (bench/ on the path)

from launchbench import rows_warm  # isort: skip
from launchbench.profile import LOCAL_SYNTHETIC  # isort: skip
from launchbench.rows import NOTES  # isort: skip

ROUNDS = 3


def run(directory: Path, **kw: bool) -> dict[str, dict]:  # type: ignore[type-arg]
    return asyncio.run(rows_warm.measure(directory, LOCAL_SYNTHETIC, rounds=ROUNDS, runs=1, **kw))


def test_fake_rows_are_exact_and_warm_beats_cold(short_tmp: Path) -> None:
    got = run(short_tmp)
    cold, warm = got["ttft_cold_fake"], got["ttft_warm_fake"]
    assert (cold["p50_ms"], cold["p95_ms"]) == (50.0, 50.0)  # first_byte 20 + connect 30
    assert (warm["p50_ms"], warm["p95_ms"]) == (20.0, 20.0)  # the warmed connection is reused
    assert warm["p50_ms"] < cold["p50_ms"]
    assert cold["counts"]["turn_new_connections"] == ROUNDS and warm["counts"]["turn_new_connections"] == 0
    assert cold["n"] == warm["n"] == ROUNDS


def test_wall_rows_count_one_connection_per_round(short_tmp: Path) -> None:
    got = run(short_tmp)
    for kind, new in (("cold", ROUNDS), ("warm", 0)):
        row = got[f"ttft_{kind}_wall"]
        assert row["counts"] == {"rounds": ROUNDS, "accepts": ROUNDS, "turn_new_connections": new}
        assert row["n"] == ROUNDS and row["p50_ms"] > 0 and len(row["run_p50s"]) == 1
        assert row["note"].startswith("connect_ms slept, first_byte_ms not slept")
    assert got["ttft_cold_fake"]["note"].startswith(NOTES["ttft_fake"])


def test_two_fake_runs_agree_within_five_percent(short_tmp: Path) -> None:
    (short_tmp / "a").mkdir(), (short_tmp / "b").mkdir()
    first, second = run(short_tmp / "a"), run(short_tmp / "b")
    for row in ("ttft_cold_fake", "ttft_warm_fake"):
        for key in ("p50_ms", "p95_ms"):
            assert abs(first[row][key] - second[row][key]) <= 0.05 * first[row][key]
        assert first[row]["counts"] == second[row]["counts"]


def test_broken_keep_alive_shows_up_as_a_cold_warm_turn(short_tmp: Path) -> None:
    """Sabotage: the server answers `Connection: close`, so the warmed connection can't be reused."""
    got = run(short_tmp, close_after_reply=True)
    assert got["ttft_warm_fake"]["p50_ms"] == 50.0
    assert got["ttft_warm_fake"]["counts"]["turn_new_connections"] == ROUNDS
