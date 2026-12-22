"""F068 (docs/sprints/F068.md D2): production runs the turn loop. `RunSettings()` loops with a 30-step cap,
`settings_for` carries both to the run, and no brain code turns the loop off or lifts the cap."""

import re
from pathlib import Path

from hc.cli.task_body import settings_for
from hc.session.planner_route import PlannerRoute
from hc.session.run_once import RunSettings
from hc.session.task_loop import MAX_STEPS

BRAIN = Path(__file__).resolve().parents[2] / "brain" / "hc"
OFF = re.compile(r"\bloop\s*=\s*False|\bmax_steps\s*=")
ALLOWED = {"session/turn_parts.py", "cli/task_body.py"}  # the field's default; the carry-over


def test_production_defaults_loop_with_thirty_steps() -> None:
    assert MAX_STEPS == 30
    settings = RunSettings()
    assert settings.loop is True and settings.max_steps == MAX_STEPS


def test_settings_for_carries_the_loop_and_the_cap() -> None:
    base = RunSettings(loop=False, max_steps=7)
    got = settings_for(PlannerRoute(provider=object(), model="m", custom_host=False, decisions=None), base)
    assert (got.loop, got.max_steps) == (False, 7)
    default = settings_for(PlannerRoute(provider=object(), model="m", custom_host=False, decisions=None),
                           RunSettings())  # fmt: skip
    assert (default.loop, default.max_steps) == (True, MAX_STEPS)


def test_no_brain_code_turns_the_loop_off_or_moves_the_cap() -> None:
    found = []
    for path in BRAIN.rglob("*.py"):
        rel = path.relative_to(BRAIN).as_posix()
        if rel in ALLOWED:
            continue
        if OFF.search(path.read_text(encoding="utf-8")):
            found.append(rel)
    assert found == [], f"{found}: production must keep RunSettings' loop and cap (docs/sprints/F068.md D2)"
