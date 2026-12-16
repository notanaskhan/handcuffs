"""F006: timing log (docs/sprints/F006.md rev 2)."""

import datetime
import json
import os
import stat
import time
from pathlib import Path
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import ActionId, AgentId, TurnId
from hc.telemetry.timing import SPANS, TimingLog, default_dir

AGENT = AgentId("agt_t")
DAY = datetime.date(2026, 12, 16)


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def make(tmp_path: Path, errors: list[OSError] | None = None) -> tuple[TimingLog, FakeClock, Path]:
    clock = FakeClock(start_ns=1000, date=DAY)
    sink = errors if errors is not None else []
    log = TimingLog(tmp_path / "logs", clock, on_error=sink.append)
    return log, clock, tmp_path / "logs" / "timing-20261216.jsonl"


def test_spans_are_json_lines_with_required_fields_before_close(tmp_path: Path) -> None:
    log, clock, path = make(tmp_path)
    log.span(agent=AGENT, span="observe", ms=12.5, turn=TurnId("trn_1"))
    clock.advance(500)
    log.span(agent=AGENT, span="gate", ms=0.2, step=3, action=ActionId("act_1"), model="claude-x",
             app="com.apple.Notes", outcome="allow")  # fmt: skip
    got = lines(path)  # read before close(): every line already flushed
    assert len(got) == 2
    first = {"ts_ns": 1000, "agent": "agt_t", "span": "observe", "ms": 12.5}
    assert got[0] == {**first, "turn": "trn_1", "step": None, "action": None}
    assert got[1]["ts_ns"] == 1500 and got[1]["model"] == "claude-x" and got[1]["outcome"] == "allow"
    assert "provider" not in got[1]
    log.close()


def test_every_plan_span_is_allowed_and_others_rejected(tmp_path: Path) -> None:
    log, _, path = make(tmp_path)
    assert len(SPANS) == 13
    for name in sorted(SPANS):
        log.span(agent=AGENT, span=name, ms=1)
    with pytest.raises(ValueError):
        log.span(agent=AGENT, span="screen_text", ms=1)
    assert len(lines(path)) == 13


@pytest.mark.parametrize("field", ["text", "prompt", "key", "screen"])
def test_prose_fields_do_not_exist(tmp_path: Path, field: str) -> None:
    log, _, path = make(tmp_path)
    with pytest.raises(TypeError):
        log.span(agent=AGENT, span="observe", ms=1, **{field: "secret words"})
    assert not path.exists() or "secret" not in path.read_text()


@pytest.mark.parametrize(
    "bad",
    [
        {"model": "gpt 5"},
        {"model": "x\ny"},
        {"provider": "a" * 101},
        {"app": "Notes app"},
        {"outcome": "Allowed!"},
        {"ms": -1},
        {"ms": float("nan")},
        {"ms": float("inf")},
        {"ms": True},
        {"agent": "agt_t"},
        {"turn": "trn_1"},
        {"step": -1},
    ],
)
def test_bad_values_raise_and_write_nothing(tmp_path: Path, bad: dict[str, Any]) -> None:
    log, _, path = make(tmp_path)
    with pytest.raises((TypeError, ValueError)):
        log.span(**{"agent": AGENT, "span": "observe", "ms": 1, **bad})
    assert not path.exists() or path.read_text() == ""


def test_date_change_rotates_to_a_new_file_and_closes_the_old_one(tmp_path: Path) -> None:
    log, clock, path = make(tmp_path)
    log.span(agent=AGENT, span="observe", ms=1)
    old_fd = log._fd
    assert old_fd is not None
    clock.set_date(DAY + datetime.timedelta(days=1))
    log.span(agent=AGENT, span="gate", ms=2)
    log.close()
    assert [x["span"] for x in lines(path)] == ["observe"]
    assert [x["span"] for x in lines(tmp_path / "logs" / "timing-20261217.jsonl")] == ["gate"]
    with pytest.raises(OSError):
        os.fstat(old_fd)  # closed at rotation (and nothing reopened it)


def test_permissions_are_tight_even_with_loose_umask_and_existing_files(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir(mode=0o755)
    existing = logs / "timing-20261216.jsonl"
    existing.write_text("")
    existing.chmod(0o644)
    old = os.umask(0o022)
    try:
        log, _, path = make(tmp_path)
        log.span(agent=AGENT, span="observe", ms=1)
        log.close()
    finally:
        os.umask(old)
    assert stat.S_IMODE(logs.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_symlinked_file_is_refused_and_target_untouched(tmp_path: Path) -> None:
    errors: list[OSError] = []
    log, _, path = make(tmp_path, errors)
    path.parent.mkdir()
    target = tmp_path / "elsewhere.txt"
    target.write_text("keep")
    path.symlink_to(target)
    log.span(agent=AGENT, span="observe", ms=1)
    assert target.read_text() == "keep"
    assert len(errors) == 1


def test_symlinked_directory_is_refused(tmp_path: Path) -> None:
    errors: list[OSError] = []
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "logs").symlink_to(real)
    log = TimingLog(tmp_path / "logs", FakeClock(date=DAY), on_error=errors.append)
    log.span(agent=AGENT, span="observe", ms=1)
    assert list(real.iterdir()) == [] and len(errors) == 1


def test_write_failures_drop_spans_report_once_per_streak_and_recover(tmp_path: Path) -> None:
    # A directory where the log file should be makes every open fail (EISDIR), like a full or broken disk.
    # (A read-only log dir isn't a failure here: the log owns its dir and tightens it to 0700 itself.)
    errors: list[OSError] = []
    log, _, path = make(tmp_path, errors)
    path.mkdir(parents=True)
    for _ in range(5):
        log.span(agent=AGENT, span="observe", ms=1)  # never raises
    assert len(errors) == 1
    path.rmdir()
    log.span(agent=AGENT, span="gate", ms=1)
    assert [x["span"] for x in lines(path)] == ["gate"]
    log.close()
    path.unlink()
    path.mkdir()
    log.span(agent=AGENT, span="observe", ms=1)
    assert len(errors) == 2  # a new failure streak is reported again


def test_ten_thousand_spans_under_a_second(tmp_path: Path) -> None:
    log, _, path = make(tmp_path)
    start = time.perf_counter()
    for i in range(10_000):
        log.span(agent=AGENT, span="dispatch", ms=i)
    assert time.perf_counter() - start < 1.0
    assert len(path.read_text().splitlines()) == 10_000


def test_default_dir_is_the_plan_path_and_creates_nothing() -> None:
    path = default_dir()
    assert path == Path.home() / "Library/Logs/handcuffs"
    assert default_dir() == path


def test_a_raising_error_callback_never_reaches_the_caller(tmp_path: Path) -> None:
    def explode(err: OSError) -> None:
        raise RuntimeError("reporting failed")

    log = TimingLog(tmp_path / "logs", FakeClock(date=DAY), on_error=explode)
    (tmp_path / "logs" / "timing-20261216.jsonl").mkdir(parents=True)
    log.span(agent=AGENT, span="observe", ms=1)  # must not raise


def test_huge_int_ms_is_a_value_error(tmp_path: Path) -> None:
    log, _, _ = make(tmp_path)
    with pytest.raises(ValueError):
        log.span(agent=AGENT, span="observe", ms=10**400)


def test_threads_write_whole_lines_in_time_order(tmp_path: Path) -> None:
    import threading

    clock = FakeClock(date=DAY)
    log = TimingLog(tmp_path / "logs", clock)

    def worker() -> None:
        for _ in range(500):
            clock.advance(1)
            log.span(agent=AGENT, span="dispatch", ms=1)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    got = lines(tmp_path / "logs" / "timing-20261216.jsonl")
    assert len(got) == 2000
    stamps = [x["ts_ns"] for x in got]
    assert stamps == sorted(stamps)
