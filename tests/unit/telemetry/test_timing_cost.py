"""F116: the `cost` span and CostCounts (docs/sprints/F116.md rev 2 items 3, 11 and a)."""

import dataclasses
import datetime
import json
from pathlib import Path
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import AgentId, TurnId
from hc.core.spans import COST_MUSD_MAX, COUNT_MAX, PRICE_MAX, CostCounts
from hc.telemetry import timing
from hc.telemetry.timing import SPANS, TimingLog

AGENT = AgentId("agt_t")
GOOD = CostCounts(in_tokens=1234, out_tokens=567, approx=False, cost_musd=8138, prices_date=20261217)


def make(tmp_path: Path) -> tuple[TimingLog, Path]:
    clock = FakeClock(start_ns=1000, date=datetime.date(2026, 12, 16))
    log = TimingLog(tmp_path / "logs", clock, on_error=lambda e: None)
    return log, tmp_path / "logs/timing-20261216.jsonl"


def records(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_cost_span_records_typed_fields(tmp_path: Path) -> None:
    assert "cost" in SPANS
    log, path = make(tmp_path)
    log.span(agent=AGENT, turn=TurnId("trn_1"), span="cost", ms=0, model="claude-sonnet-5-5",
             provider="anthropic", app="com.apple.Notes", cost=GOOD)  # fmt: skip
    log.close()
    (got,) = records(path)
    assert got["in_tokens"] == 1234 and got["out_tokens"] == 567 and got["approx"] is False
    assert got["cost_musd"] == 8138 and got["prices_date"] == 20261217
    assert got["span"] == "cost" and got["ms"] == 0 and got["agent"] == "agt_t"


def test_unknown_cost_has_no_cost_field_never_zero(tmp_path: Path) -> None:
    log, path = make(tmp_path)
    log.span(agent=AGENT, span="cost", ms=0, cost=CostCounts(in_tokens=10, out_tokens=2, approx=True))
    log.close()
    (got,) = records(path)
    assert "cost_musd" not in got and "prices_date" not in got
    assert got["approx"] is True


def test_cost_counts_only_on_cost_span_and_cost_span_needs_them(tmp_path: Path) -> None:
    log, path = make(tmp_path)
    with pytest.raises(ValueError):
        log.span(agent=AGENT, span="inference", ms=1, cost=GOOD)
    with pytest.raises(TypeError):
        log.span(agent=AGENT, span="cost", ms=0)
    log.close()
    assert not path.exists() or path.read_text() == ""


@pytest.mark.parametrize("ms", [1, 0.5, 1e-9])
def test_cost_span_refuses_nonzero_ms(tmp_path: Path, ms: float) -> None:
    log, _ = make(tmp_path)
    with pytest.raises(ValueError):
        log.span(agent=AGENT, span="cost", ms=ms, cost=GOOD)


def test_cost_counts_subclass_or_lookalike_refused(tmp_path: Path) -> None:
    log, _ = make(tmp_path)

    @dataclasses.dataclass(frozen=True)
    class Fake:
        in_tokens: int = 1

    with pytest.raises(TypeError):
        log.span(agent=AGENT, span="cost", ms=0, cost=Fake())  # type: ignore[arg-type]


def test_cost_musd_bound_is_derived_from_token_and_price_caps(tmp_path: Path) -> None:
    assert COST_MUSD_MAX == 2 * COUNT_MAX * PRICE_MAX
    assert timing.COUNT_MAX == COUNT_MAX
    top = CostCounts(in_tokens=COUNT_MAX, out_tokens=COUNT_MAX, approx=False, cost_musd=COST_MUSD_MAX,
                     prices_date=20261217)  # fmt: skip
    log, path = make(tmp_path)
    log.span(agent=AGENT, span="cost", ms=0, cost=top)
    log.close()
    assert records(path)[0]["cost_musd"] == COST_MUSD_MAX
    with pytest.raises(ValueError):
        CostCounts(in_tokens=1, out_tokens=1, approx=False, cost_musd=COST_MUSD_MAX + 1, prices_date=20261217)


@pytest.mark.parametrize(
    "kw",
    [
        {"in_tokens": -1},
        {"in_tokens": COUNT_MAX + 1},
        {"out_tokens": True},
        {"in_tokens": 1.0},
        {"approx": 1},
        {"cost_musd": -1},
        {"cost_musd": 1.5},
        {"cost_musd": True},
        {"prices_date": 20261332},
        {"prices_date": 20260230},
        {"prices_date": 20261200},
        {"prices_date": 99},
        {"prices_date": "20261217"},
        {"prices_date": True},
    ],
)
def test_cost_counts_validate(kw: dict[str, Any]) -> None:
    base: dict[str, Any] = {"in_tokens": 1, "out_tokens": 1, "approx": False, "cost_musd": 1,
                            "prices_date": 20261217}  # fmt: skip
    with pytest.raises((TypeError, ValueError)):
        CostCounts(**{**base, **kw})


# --- F151: the decision_cost span (one per decisions-model call) ---------------------------------------


def test_decision_cost_span_records_typed_fields(tmp_path: Path) -> None:
    assert "decision_cost" in SPANS and frozenset({"cost", "decision_cost"}) == timing.COST_SPANS
    log, path = make(tmp_path)
    log.span(agent=AGENT, turn=TurnId("trn_1"), span="decision_cost", ms=0, model="claude-sonnet-5-5",
             provider="anthropic", app="com.apple.Notes", cost=GOOD)  # fmt: skip
    log.close()
    (got,) = records(path)
    assert got["span"] == "decision_cost" and got["cost_musd"] == 8138 and got["in_tokens"] == 1234


def test_decision_cost_span_rules(tmp_path: Path) -> None:
    log, path = make(tmp_path)
    with pytest.raises(ValueError):
        log.span(agent=AGENT, span="decision_cost", ms=1, cost=GOOD)
    with pytest.raises(TypeError):
        log.span(agent=AGENT, span="decision_cost", ms=0)
    with pytest.raises(ValueError):
        log.span(agent=AGENT, span="decision", ms=1, cost=GOOD)
    log.close()
    assert not path.exists() or path.read_text() == ""
