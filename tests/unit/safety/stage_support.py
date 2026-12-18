"""F062: the real default stages without PreUndoTypingStage, for Live tests whose subject is another stage.

PreUndoTypingStage (docs/sprints/F062.md § 4) is temporary: F063 deletes it. It only ever denies, so
leaving it out can only hide a stricter outcome, never a looser one. Its own tests (test_pre_undo.py), the
stage-order tests and the action-path guardrails keep the full `default_stages()`.
"""

from typing import Any

import pytest

from hc.safety import pre_undo
from hc.safety.pre_undo import PreUndoTypingStage
from hc.safety.stages import default_stages


def stages_without_pre_undo() -> list[Any]:
    stages = default_stages()
    kept = [s for s in stages if not isinstance(s, PreUndoTypingStage)]
    assert len(kept) == len(stages) - 1, "the real default stages hold exactly one PreUndoTypingStage"
    return kept


def lift_pre_undo_guard(monkeypatch: pytest.MonkeyPatch, *bundle_ids: str) -> None:
    """As if the human widened the pre-undo allow-list (docs/sprints/F062.md § 4, Decision 1), for Live
    session tests whose subject is another defence. The guard's own tests and the action-path guardrails
    never lift it."""
    widened = frozenset({*pre_undo.PRE_UNDO_LIVE_APPS, *bundle_ids})
    monkeypatch.setattr(pre_undo, "PRE_UNDO_LIVE_APPS", widened)
