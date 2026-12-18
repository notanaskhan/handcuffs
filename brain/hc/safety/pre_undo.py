"""Live typing only in the practice app until undo exists (F062 REQUIRED item (a); docs/sprints/F062.md § 4,
Rev 2 R4; ADR 0048). Temporary: F063 (the undo command) deletes this stage and its tests.

In Live, a `put` and a text-editing `keys` (reasons `keys:type:` / `keys:delete:`, from the gate's own
classifier) are denied with `deny.live_typing_no_undo` unless the app's bundle id is exactly in
PRE_UNDO_LIVE_APPS. Rehearsal is untouched (the dispatcher adds a fixed suffix so the gap is visible).
Bundle ids compare exactly: no prefix, no case folding. Widening the list is the human's decision.
"""

from typing import Any

from hc.core.action import Action, Verb
from hc.safety.gate import GateContext, Mode, Outcome, StageResult
from hc.safety.intent import DELETE_KEYS, TYPE_KEYS, classify

RULE = "deny.live_typing_no_undo"
PRE_UNDO_LIVE_APPS = frozenset({"dev.hcfixture.FixtureApp"})
_ALLOW = StageResult(Outcome.ALLOW)
_DENY = StageResult(Outcome.DENY, (RULE,), ("pre_undo:no_undo",))


def blocks_live(action: Action, resolver: Any) -> bool:
    """Whether this action would be denied in Live (the dispatcher's Rehearsal suffix asks the same)."""
    if action.app.bundle_id in PRE_UNDO_LIVE_APPS:
        return False
    if action.verb is Verb.PUT:
        return True
    if action.verb is not Verb.KEYS:
        return False
    reasons = classify(action, resolver).reasons
    return any(r.startswith((TYPE_KEYS, DELETE_KEYS)) for r in reasons)


class PreUndoTypingStage:
    name = "pre_undo"

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        if ctx.mode is not Mode.LIVE:
            return _ALLOW
        return _DENY if blocks_live(action, ctx.resolver) else _ALLOW
