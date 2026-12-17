"""F139 `make bench` end to end (feature steps 1 and 4): the offline guard, the table, the outputs, every exit
path, and the guard still on after each in-process run (nesting-safe)."""

import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import offline_guard
from unit.bench.support import ROOT, ROW_IDS
from unit.bench.test_rows_stop import YieldsAfterStop

import launch  # isort: skip
from launchbench import rows_dispatch, runner  # isort: skip
from launchbench.profile import LABEL  # isort: skip

SMALL = ["--rounds", "2", "--samples", "2", "--runs", "1"]
DUMMY_KEY = "sk-test-dummy-f139"


def still_guarded() -> None:
    assert offline_guard.active()
    with pytest.raises(offline_guard.OfflineError):
        socket.create_connection(("127.0.0.1", 9), timeout=0.2)


def run(out: Path, hooks: runner.Hooks | None = None, extra: list[str] | None = None) -> int:
    try:
        return launch.main([*SMALL, "--out", str(out), *(extra or [])], hooks)
    finally:
        still_guarded()


def test_success_writes_json_and_markdown_and_keeps_the_guard(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(tmp_path) == 0
    out = capsys.readouterr().out
    assert "offline guard: on" in out and LABEL in out and all(row_id in out for row_id in ROW_IDS)
    data = json.loads((tmp_path / "launch.json").read_text(encoding="utf-8"))
    assert "failed" not in data and data["label"] == LABEL
    assert (tmp_path / "launch.md").read_text(encoding="utf-8").startswith("## ")


def test_guard_not_active_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                         capsys: pytest.CaptureFixture[str]) -> None:  # fmt: skip
    monkeypatch.setattr(offline_guard, "active", lambda: False)
    try:
        assert launch.main([*SMALL, "--out", str(tmp_path)]) == 1
    finally:
        monkeypatch.undo()
        still_guarded()
    assert launch.GUARD_OFF in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_a_bad_flag_writes_nothing(tmp_path: Path) -> None:
    assert run(tmp_path, extra=["--runs", "9"]) == 2
    assert run(tmp_path / "missing") == 2
    assert list(tmp_path.iterdir()) == []


def failed(out: Path) -> dict[str, Any]:
    assert not (out / "launch.md").exists()
    data: dict[str, Any] = json.loads((out / "launch.json").read_text(encoding="utf-8"))
    return data


def test_broken_keep_alive_fails_with_json_and_no_markdown(tmp_path: Path) -> None:
    assert run(tmp_path, runner.Hooks(close_after_reply=True)) == 1
    data = failed(tmp_path)
    assert data["failed"] == "warm not faster than cold"
    assert {row["id"]: row["p50_ms"] for row in data["rows"]}["ttft_warm_fake"] == 50.0


def test_a_chunk_after_the_stop_fails_the_bench(tmp_path: Path) -> None:
    assert run(tmp_path, runner.Hooks(stop_provider=YieldsAfterStop)) == 1
    data = failed(tmp_path)
    assert data["failed"] == "event after stop"
    stop = next(row for row in data["rows"] if row["id"] == "stop_handled")
    assert stop["counts"]["chunks_after_stop"] >= 1


def test_an_act_in_the_dispatch_row_fails_the_bench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def pair(timer: Any = None) -> tuple[float, dict[str, int]]:
        return 0.1, {"planned": rows_dispatch.N, "acts": 1, "gates": rows_dispatch.N, "failed_turns": 0}

    monkeypatch.setattr(rows_dispatch, "pair", pair)
    assert run(tmp_path) == 1
    assert failed(tmp_path)["failed"] == "act sent in the dispatch row"


def test_the_timeout_fails_with_partial_json(tmp_path: Path) -> None:
    assert run(tmp_path, runner.Hooks(timeout_s=0.001)) == 1
    data = failed(tmp_path)
    assert data["failed"] == "timeout"
    assert {row["status"] for row in data["rows"]} <= {"not_measured", "not_available", "ok"}


def test_make_bench_runs_the_launch_bench() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert "uv run --locked python bench/launch.py" in makefile
    assert not (ROOT / "bench/harness.py").exists()  # reserved for F099


def test_subprocess_run_offline_with_no_keys(tmp_path: Path) -> None:
    """Feature step 1, as `make bench` runs it: a fresh process installs its own guard. A planted key never
    shows up anywhere, and no hc module is loaded before the guard."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("HC_")}
    env["HC_ANTHROPIC_KEY"] = DUMMY_KEY
    done = subprocess.run(
        [sys.executable, str(ROOT / "bench/launch.py"), "--rounds", "3", "--samples", "3", "--runs", "1",
         "--out", str(tmp_path), "--report-preinstall-modules"],
        capture_output=True, text=True, env=env, timeout=120, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert "preinstall hc modules: 0" in done.stdout and "offline guard: on" in done.stdout
    assert LABEL in done.stdout and all(row_id in done.stdout for row_id in ROW_IDS)
    texts = [done.stdout, done.stderr] + [p.read_text(encoding="utf-8") for p in tmp_path.iterdir()]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["launch.json", "launch.md"]
    for text in texts:
        assert DUMMY_KEY not in text and "HC_ANTHROPIC_KEY" not in text
    data = json.loads((tmp_path / "launch.json").read_text(encoding="utf-8"))
    rows = {row["id"]: row for row in data["rows"]}
    assert rows["ttft_warm_fake"]["p50_ms"] < rows["ttft_cold_fake"]["p50_ms"]
    assert rows["ttft_cold_fake"]["n"] == 3 and rows["stop_handled"]["n"] == 3
