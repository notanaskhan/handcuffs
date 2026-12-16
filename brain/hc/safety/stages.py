"""Gate stages that exist so far. Order and owners: hard-deny (F018), permission labels (F040), scope /
allowed apps (F041), always-confirm (F038, this file), risk (F045/F046), name floor (F039).
default_stages() grows with them.
"""

import re
from typing import Any

from hc.core.action import Action, IntentClass, Verb
from hc.safety.gate import GateContext, Outcome, StageResult
from hc.safety.intent import ALWAYS_CONFIRM, classify

_ENGLISH = re.compile(r"en(?:[-_][a-z0-9]{2,8})*", re.IGNORECASE)


def is_english(language: str | None) -> bool:
    """en, en-GB, en_US, EN-us. Unknown (None, "", malformed) is not English: the gate fails closed."""
    return isinstance(language, str) and _ENGLISH.fullmatch(language) is not None


class AlwaysConfirmStage:
    """Classifies the action itself (never trusts Action.intent) and asks whenever the classifier says so."""

    name = "always_confirm"

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        result = classify(action, ctx.resolver)
        if result.needs_confirm:
            rule = result.intent.value if result.intent in ALWAYS_CONFIRM else "uncertain"
            return StageResult(Outcome.CONFIRM_MUST, (f"always_confirm.{rule}",), result.reasons)
        if action.verb in (Verb.TAP, Verb.PICK) and not is_english(ctx.ui_language):
            # English-only keyword sets (F012): on any other or unknown UI language, every press asks.
            return StageResult(Outcome.CONFIRM_MUST, ("always_confirm.non_english_ui",), result.reasons)
        return StageResult(Outcome.ALLOW, (), result.reasons)


def default_stages() -> list[Any]:
    return [AlwaysConfirmStage()]


__all__ = ["AlwaysConfirmStage", "IntentClass", "default_stages", "is_english"]
