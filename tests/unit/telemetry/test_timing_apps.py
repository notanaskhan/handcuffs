"""F191 D15: the `apps` span carries counts only: `apps` (entries) and `truncated`, on that span alone, with
the outcome `listed`, `refused`, `timeout`, `invalid` or `skipped`. Never a name or a bundle id beyond `app`.
"""

import json
from pathlib import Path

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import AgentId
from hc.telemetry.timing import OUTCOMES, SPANS, TimingLog

AGENT = AgentId("agt_cli")


def lines(tmp_path: Path) -> list[dict[str, object]]:
    return [json.loads(x) for p in sorted(tmp_path.iterdir()) for x in p.read_text().splitlines()]


def test_apps_is_a_span_with_its_outcomes() -> None:
    assert "apps" in SPANS
    assert {"listed", "refused", "timeout", "invalid", "skipped"} <= OUTCOMES


def test_counts_are_recorded(tmp_path: Path) -> None:
    log = TimingLog(tmp_path, FakeClock())
    log.span(agent=AGENT, span="apps", ms=12.5, outcome="listed", apps=1234, truncated=False)
    log.span(agent=AGENT, span="apps", ms=300.0, outcome="timeout")
    log.close()
    first, second = lines(tmp_path)
    assert (first["apps"], first["truncated"], first["outcome"]) == (1234, False, "listed")
    assert "apps" not in second and "truncated" not in second


@pytest.mark.parametrize("fields", [{"apps": 3}, {"truncated": True}])
def test_counts_only_on_the_apps_span(tmp_path: Path, fields: dict[str, object]) -> None:
    log = TimingLog(tmp_path, FakeClock())
    with pytest.raises(ValueError):
        log.span(agent=AGENT, span="observe", ms=1.0, **fields)  # type: ignore[arg-type]


@pytest.mark.parametrize("fields", [{"apps": -1}, {"apps": "3"}, {"apps": True}, {"truncated": 1},
                                    {"apps": 10**10}])  # fmt: skip
def test_counts_are_typed(tmp_path: Path, fields: dict[str, object]) -> None:
    log = TimingLog(tmp_path, FakeClock())
    with pytest.raises((TypeError, ValueError)):
        log.span(agent=AGENT, span="apps", ms=1.0, **fields)  # type: ignore[arg-type]
