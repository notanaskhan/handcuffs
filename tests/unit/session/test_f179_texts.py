"""F179 § 5 row 7: every new refusal and note is fixed text with a rule id; nothing the app wrote (labels,
values, window title, app name) appears in an F179 line, a record or a span."""

from typing import Any

import pytest

from guardrails.action_path_drivers import YES, Case, rig
from hc.safety.focus_moved import FOCUS_MOVED, RECHECK_FAILED
from hc.session import run_text as text
from unit.session.run_support import CANARY, Spans, element, lines, new_session, observation, turn
from unit.session.test_refocus_live import Watch, moved


@pytest.fixture(autouse=True)
def _one_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    """web-act: a moved focus or a failed re-check now re-plans from a fresh look (within the stale cap); these
    tests pin the first turn's refusal, so the cap is 0 here (the re-plan itself: test_replan_after_wait.py)."""
    from hc.session import run_loop

    monkeypatch.setattr(run_loop, "MAX_STALE_REPLANS", 0)

pytestmark = pytest.mark.asyncio
ROWS = [
    element("e5", "AXButton", "Send", near=CANARY),  # always_confirm.send: confirm_must
    element("e7", "AXTextArea", CANARY, flags=("enabled", "focused", "editable"), value=CANARY),
    element("e11", "AXTextField", f"Title {CANARY}", flags=("enabled", "editable")),
]
WINDOW = {"frame": {"x": 1, "y": 1, "w": 9, "h": 9}, "title": CANARY}
APP = {"bundle_id": "com.apple.Notes", "name": CANARY, "pid": 4242}
MARKERS = (FOCUS_MOVED, RECHECK_FAILED, text.FOCUS_MOVED, text.RECHECK_FAILED, text.REPLAN_CAP, "language of")
CASES = [(moved, FOCUS_MOVED, text.REPLAN_CAP), (lambda b: None, RECHECK_FAILED, text.REPLAN_CAP)]  # web-act


def reply(language: str | None = "en") -> Any:
    return observation(elements=ROWS, app_language=language, window=WINDOW, app=APP)


def f179_lines(run: Any, printed: list[str]) -> list[str]:
    return [line for line in [*run.out, *run.err, *printed] if any(m in line for m in MARKERS)]


@pytest.mark.parametrize(("change", "rule", "line"), CASES)
async def test_refusals_after_a_wait_carry_no_app_text(
    monkeypatch: pytest.MonkeyPatch, change: Any, rule: str, line: str
) -> None:
    r = rig(monkeypatch, Case("yes", ("tap e5",), 0, answers=(YES,)))
    spans = Spans()
    r.session._timing = spans
    Watch(change=change).install(monkeypatch, r)
    run = await turn(lines("tap e5"), session=r.session, reply=reply())
    printed: list[str] = r.session.printed  # type: ignore[attr-defined]
    found = f179_lines(run, printed)
    assert any(rule in entry for entry in found) and sum(line in entry for entry in run.err) == 1
    assert all(CANARY not in entry for entry in found)
    assert CANARY not in repr(spans.rows) and CANARY not in repr(run.spans.rows)


async def test_the_unknown_language_note_names_only_the_session_target() -> None:
    session = new_session(language=None)
    run = await turn(lines('say "hi"'), session=session, reply=reply(language=None))
    notes = [entry for entry in run.out if "language of" in entry]
    assert notes == [text.language_unknown("Notes")] and CANARY not in notes[0]
