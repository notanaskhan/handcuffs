"""F151 test step 3: plan.md section 4.4 lists every timing span, including the decision and prompt spans.

The planner owns plan.md; when this fails, the fix is a plan edit, not a code edit.
"""

import re
from pathlib import Path

from hc.telemetry.timing import SPANS

PLAN = Path(__file__).parents[2] / "docs/plan.md"
FIX = "Fix: add the span to plan.md 4.4 (the planner owns plan.md)"
NAMED = ("decision", "decision_addressed", "decision_step_done", "decision_plan_stale", "decision_cost",
         "prompt", "cost")  # fmt: skip


def section_4_4() -> str:
    text = PLAN.read_text(encoding="utf-8")
    start = text.index("### 4.4 ")
    end = text.find("\n### ", start + 1)
    return text[start : end if end != -1 else len(text)]


def listed() -> set[str]:
    return set(re.findall(r"`([a-z_]+)`", section_4_4()))


def test_plan_4_4_lists_every_timing_span() -> None:
    missing = sorted(SPANS - listed())
    assert not missing, f"plan.md 4.4 doesn't list {missing}. {FIX}"


def test_plan_4_4_names_the_decision_prompt_and_cost_spans() -> None:
    assert set(NAMED) <= SPANS
    missing = [name for name in NAMED if name not in listed()]
    assert not missing, f"plan.md 4.4 doesn't list {missing}. {FIX}"
