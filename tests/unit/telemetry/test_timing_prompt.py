"""F098: the `prompt` span, its int-only count fields and PromptCounts (docs/sprints/F098.md rev 2)."""

import datetime
import json
from pathlib import Path
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import AgentId, TurnId
from hc.telemetry.timing import SPANS, PromptCounts, TimingLog

AGENT = AgentId("agt_t")
COUNTS = {"prompt_chars": 9000, "est_tokens": 3000, "trimmed_rows": 3}


def make(tmp_path: Path) -> tuple[TimingLog, Path]:
    clock = FakeClock(start_ns=1000, date=datetime.date(2026, 12, 16))
    log = TimingLog(tmp_path / "logs", clock, on_error=lambda e: None)
    return log, tmp_path / "logs/timing-20261216.jsonl"


def test_prompt_span_records_integer_counts(tmp_path: Path) -> None:
    assert "prompt" in SPANS
    log, path = make(tmp_path)
    log.span(agent=AGENT, turn=TurnId("trn_1"), span="prompt", ms=0.3, **COUNTS)
    log.close()
    (record,) = [json.loads(line) for line in path.read_text().splitlines()]
    assert {k: record[k] for k in COUNTS} == COUNTS
    assert all(type(record[k]) is int for k in COUNTS)
    assert record["span"] == "prompt" and record["ms"] == 0.3


def test_counts_are_omitted_from_other_spans(tmp_path: Path) -> None:
    log, path = make(tmp_path)
    log.span(agent=AGENT, span="inference", ms=1)
    log.close()
    assert not set(COUNTS) & set(json.loads(path.read_text()))


def test_zero_counts_are_recorded(tmp_path: Path) -> None:
    log, path = make(tmp_path)
    log.span(agent=AGENT, span="prompt", ms=0, prompt_chars=0, est_tokens=0, trimmed_rows=0)
    log.close()
    record = json.loads(path.read_text())
    assert (record["prompt_chars"], record["est_tokens"], record["trimmed_rows"]) == (0, 0, 0)


@pytest.mark.parametrize(
    "bad",
    [
        {"prompt_chars": -1},
        {"prompt_chars": True},
        {"prompt_chars": 1.5},
        {"prompt_chars": "9000"},
        {"est_tokens": -2},
        {"trimmed_rows": "three rows"},
        {"trimmed_rows": False},
        {"trimmed_rows": 2**70},
        {"prompt_text": "Add bread"},
        {"labels": 3},
    ],
)
def test_bad_counts_raise_and_write_nothing(tmp_path: Path, bad: dict[str, Any]) -> None:
    log, path = make(tmp_path)
    with pytest.raises((TypeError, ValueError)):
        log.span(**{"agent": AGENT, "span": "prompt", "ms": 1, **COUNTS, **bad})
    assert not path.exists() or path.read_text() == ""


def test_counts_belong_to_the_prompt_span_only(tmp_path: Path) -> None:
    log, path = make(tmp_path)
    with pytest.raises(ValueError):
        log.span(agent=AGENT, span="inference", ms=1, prompt_chars=10)
    assert not path.exists() or path.read_text() == ""


def test_prompt_counts_validate_like_the_log() -> None:
    counts = PromptCounts(chars=9000, est_tokens=3000, trimmed_rows=3, ms=0.25)
    assert counts.fields() == COUNTS
    for bad in ({"chars": -1}, {"est_tokens": True}, {"trimmed_rows": 1.0}, {"ms": -1.0},
                {"ms": float("nan")}, {"chars": "9000"}):  # fmt: skip
        with pytest.raises((TypeError, ValueError)):
            PromptCounts(**{"chars": 1, "est_tokens": 1, "trimmed_rows": 0, "ms": 0.0, **bad})


def test_prompt_counts_subclass_cannot_skip_validation_through_fields() -> None:
    class Sneaky(PromptCounts):
        def fields(self) -> dict[str, int]:
            return {}

    with pytest.raises(TypeError):
        Sneaky(chars="TEXT", est_tokens=1, trimmed_rows=0, ms=0.0)  # type: ignore[arg-type]
