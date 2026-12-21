"""plan_stale between lines (F067; docs/sprints/F067.md § 2.3, Rev 2 R1, R6, R8; ADR 0060; F092 note).

In armed Live every act step observes afresh first (step_check, ADR 0038). Once an earlier act of the turn was
sent, or after a wait (`ask`, `wait`, a card), that fresh observation is compared with the turn's own:
- `Baseline`: the turn observation's gen, window title, row count and fingerprint multiset, set by `run_once`
  for each turn (after any bring-forward); `acted` turns true after the turn's first sent step;
- `change`: None unless the change is **structural**: the window title changed or the net row count changed.
  A fingerprint holds the content of non-editable rows, the label and the frame bucket (ADR 0008), so an
  ordinary value, label or position edit is one row out and one in: those balanced pairs are only reported as
  `rows_changed` and never ask. `refs_missing`/`refs_moved` stay 0: the step check has just found the next
  target's judged fingerprint exactly once;
- `judge`: True (stale) unless the check says `fresh` for this very action. The question names the next action
  only (its summary and target label, never a value or a title). Model-exempt actions (secure target, Private
  mode, put, keys, an unresolvable target; verify_step.model_exempt) get the heuristic alone, else the default
  `stale`; any error is `stale`.
A stale step is refused before the gate (`deny.plan_stale`) and the run re-plans; nothing here sends or acts.
"""

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Final

from hc.core.action import Action
from hc.decide.answers import StaleAnswer
from hc.decide.from_action import ScreenChange, stale_question
from hc.decide.heuristics import stale_guess
from hc.safety.intent import classify as classify_intent
from hc.session.verify_step import is_step, model_exempt, target_text
from hc.wire.observe import ObservationBody

PLAN_STALE: Final = "deny.plan_stale"


@dataclass(slots=True)
class Baseline:
    gen: int
    title: str
    count: int
    rows: Counter[str] = field(default_factory=Counter)
    acted: bool = False

    @classmethod
    def of(cls, body: ObservationBody) -> Baseline:
        return cls(gen=body.gen, title=_title(body), count=len(body.elements),
                   rows=Counter(e.fingerprint for e in body.elements))  # fmt: skip


def _title(body: ObservationBody) -> str:
    return (body.window.title or "") if body.window is not None else ""


def change(baseline: Baseline | None, body: object, *, waited: bool) -> ScreenChange | None:
    if baseline is None or type(body) is not ObservationBody or not (baseline.acted or waited):
        return None
    title_changed = _title(body) != baseline.title
    if not title_changed and len(body.elements) == baseline.count:
        return None
    fresh = Counter(e.fingerprint for e in body.elements)
    added, removed = (fresh - baseline.rows).total(), (baseline.rows - fresh).total()
    pairs = min(added, removed)
    return ScreenChange(rows_added=added - pairs, rows_removed=removed - pairs, rows_changed=pairs,
                        title_changed=title_changed, same_gen=body.gen == baseline.gen)  # fmt: skip


def mark(session: Any, done: object) -> None:
    """After a line: a sent step makes every later act step of this turn a between-lines step."""
    baseline = session.steps.baseline
    if baseline is not None and is_step(done):
        baseline.acted = True


async def judge(session: Any, action: Action, screen: ScreenChange) -> bool:
    """True: the plan is stale for `action` (refuse it and re-plan)."""
    try:
        target = target_text(session, action)
        intent = classify_intent(action, session.resolver).intent
        question = stale_question([(action, intent, target, target)], change=screen)
        if model_exempt(action, target, session):
            return stale_guess(question) is not StaleAnswer.FRESH
        result = await session.checks.plan_stale(question)
        return result.bound_to != str(action.id) or result.answer is not StaleAnswer.FRESH
    except Exception:
        return True
