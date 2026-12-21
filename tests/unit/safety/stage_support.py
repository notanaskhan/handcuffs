"""F062 left PreUndoTypingStage in the default stages until undo existed; F063 deleted it.

These two helpers are kept as no-op shims so tests on in-flight branches (F186/F187) that still call them
merge cleanly. Remove them, and their callers, at the next gardening pass (docs/sprints/F063.md § 9).
"""

from typing import Any

import pytest

from hc.safety.stages import default_stages


def stages_without_pre_undo() -> list[Any]:
    """F063: the real default stages (there is no pre-undo stage left to drop)."""
    return default_stages()


def lift_pre_undo_guard(monkeypatch: pytest.MonkeyPatch, *bundle_ids: str) -> None:
    """F063: nothing to lift; the guard is gone."""
    del monkeypatch, bundle_ids
