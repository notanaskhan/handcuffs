"""F183 Rev 2 R3: the `confirm` span (the user's wait at a card) uses closed outcome codes and carries no
text, and no latency figure reads it."""

import json
import re
from pathlib import Path

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import AgentId
from hc.safety.focus_moved import FOCUS_MOVED, FOCUS_NOT_NEEDED, RECHECK_FAILED
from hc.session import live_confirm
from hc.session.refocus import RECHECK_CODES
from hc.telemetry.timing import OUTCOMES, SPANS, TimingLog

ROOT = Path(__file__).parents[3]
AGENT = AgentId("agt_cli")
CODES = ("yes", "no", "timeout", "cancelled", "stopped", "error")


def test_confirm_is_a_span_and_its_codes_exist() -> None:
    assert "confirm" in SPANS and live_confirm.SPAN == "confirm"
    assert set(CODES) <= OUTCOMES
    assert set(live_confirm.CODES.values()) | {"yes", "error"} == set(CODES)


@pytest.mark.parametrize("code", CODES)
def test_recorder_accepts_each_code(tmp_path: Path, code: str) -> None:
    log = TimingLog(tmp_path, FakeClock())
    log.span(agent=AGENT, span="confirm", ms=30000.0, app="com.apple.Notes", outcome=code)
    log.close()
    (line,) = [json.loads(x) for p in sorted(tmp_path.iterdir()) for x in p.read_text().splitlines()]
    assert line["span"] == "confirm" and line["outcome"] == code


@pytest.mark.parametrize("field", ["label", "text", "target_label"])
def test_no_text_fields(tmp_path: Path, field: str) -> None:
    log = TimingLog(tmp_path, FakeClock())
    with pytest.raises(TypeError):
        log.span(agent=AGENT, span="confirm", ms=1, **{field: "Send"})  # type: ignore[arg-type]
    log.close()


def test_bench_and_turn_timing_never_read_confirm() -> None:
    """The bench rows pick spans by name (bench/launchbench/rows*.py) and the turn's timing line is built only
    from the observe, prompt and planner times (hc.session.run_text.timing); neither names `confirm`."""
    for path in sorted((ROOT / "bench").rglob("*.py")):
        assert not re.search(r"""["']confirm["']""", path.read_text(encoding="utf-8")), path
    run_once = (ROOT / "brain/hc/session/run_once.py").read_text(encoding="utf-8")
    # F053 adds only the bring-forward count (no duration) to the line
    line = "text.timing(tag, observe_ms, prompt_ms, model_ms, brought=session.focus.count.total())"
    assert line in run_once


@pytest.mark.parametrize("code", sorted(set(RECHECK_CODES.values())))
def test_recheck_span_is_recordable(tmp_path: Path, code: str) -> None:
    """Found while building F183: F179's `recheck` span wasn't an allowed span and passed rule ids as
    outcomes,
    so a real TimingLog raised on every Live re-check (an internal error after every Yes)."""
    log = TimingLog(tmp_path, FakeClock())
    log.span(agent=AGENT, span="recheck", ms=3.0, app="com.apple.Notes", outcome=code)
    log.close()
    assert set(RECHECK_CODES) == {None, FOCUS_MOVED, RECHECK_FAILED, FOCUS_NOT_NEEDED}  # F053
