"""F053 (contract Rev 1 § 1.7, Rev 3 § 3.5): the `bring_forward` span carries a typed `focus_change` bool (and
only that span and `bring_back` do); `bring_back` is a span name. No text, no bundle ids beyond `app`."""

import json
from pathlib import Path

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import AgentId
from hc.telemetry.timing import SPANS, TimingLog

AGENT = AgentId("agt_cli")


def lines(tmp_path: Path) -> list[dict[str, object]]:
    return [json.loads(x) for p in sorted(tmp_path.iterdir()) for x in p.read_text().splitlines()]


def test_bring_back_is_a_span() -> None:
    assert {"bring_forward", "bring_back"} <= SPANS


@pytest.mark.parametrize(("span", "value"), [("bring_forward", True), ("bring_forward", False),
                                             ("bring_back", True), ("bring_back", False)])  # fmt: skip
def test_focus_change_is_recorded(tmp_path: Path, span: str, value: bool) -> None:
    log = TimingLog(tmp_path, FakeClock())
    log.span(agent=AGENT, span=span, ms=240.0, app="com.apple.Notes", outcome="ok", focus_change=value)
    log.close()
    (line,) = lines(tmp_path)
    assert line["focus_change"] is value and line["span"] == span


def test_focus_change_absent_when_unknown(tmp_path: Path) -> None:
    log = TimingLog(tmp_path, FakeClock())
    log.span(agent=AGENT, span="bring_forward", ms=2500.0, app="com.apple.Notes", outcome="timeout")
    log.close()
    (line,) = lines(tmp_path)
    assert "focus_change" not in line


@pytest.mark.parametrize("span", ["dispatch", "observe", "confirm"])
def test_focus_change_only_on_the_two_focus_spans(tmp_path: Path, span: str) -> None:
    log = TimingLog(tmp_path, FakeClock())
    with pytest.raises(ValueError):
        log.span(agent=AGENT, span=span, ms=1.0, focus_change=True)


@pytest.mark.parametrize("value", [1, 0, "true"])
def test_focus_change_must_be_an_exact_bool(tmp_path: Path, value: object) -> None:
    log = TimingLog(tmp_path, FakeClock())
    with pytest.raises(TypeError):
        log.span(agent=AGENT, span="bring_forward", ms=1.0, focus_change=value)  # type: ignore[arg-type]
