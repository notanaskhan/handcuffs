"""Gate stages that exist so far. Order and owners: hard-deny (F018), permission labels (F040), scope /
allowed apps (F041), always-confirm (F038, this file), risk (F045/F046), name floor (F039).
default_stages() grows with them.
"""

import re
from typing import Any

from hc.core.action import Action, IntentClass, Verb
from hc.safety.gate import REASON, GateContext, Outcome, StageResult
from hc.safety.intent import ALWAYS_CONFIRM, PRESS_KEYS, TYPE_KEYS, classify

_ENGLISH = re.compile(r"en(?:[-_][a-z0-9]{2,8})*", re.IGNORECASE)


def is_english(language: str | None) -> bool:
    """en, en-GB, en_US, EN-us. Unknown (None, "", malformed) is not English: the gate fails closed."""
    return isinstance(language, str) and _ENGLISH.fullmatch(language) is not None


def _non_english_rule(action: Action, reasons: tuple[str, ...]) -> str | None:
    """English-only keyword sets (F012) can't read other languages, so presses and typing always ask."""
    if action.verb in (Verb.TAP, Verb.PICK) or any(r.startswith(PRESS_KEYS) for r in reasons):
        return "always_confirm.non_english_ui"
    if action.verb is Verb.PUT or any(r.startswith(TYPE_KEYS) for r in reasons):
        return "always_confirm.non_english_field"  # e.g. a "Mot de passe" field that isn't a secure field
    return None


class AlwaysConfirmStage:
    """Classifies the action itself (never trusts Action.intent) and asks whenever the classifier says so."""

    name = "always_confirm"

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        result = classify(action, ctx.resolver)
        reasons = tuple(r for r in result.reasons if REASON.fullmatch(r))
        if result.needs_confirm:
            rule = result.intent.value if result.intent in ALWAYS_CONFIRM else "uncertain"
            return StageResult(Outcome.CONFIRM_MUST, (f"always_confirm.{rule}",), reasons)
        if not is_english(ctx.ui_language):
            rule_id = _non_english_rule(action, result.reasons)
            if rule_id is not None:
                return StageResult(Outcome.CONFIRM_MUST, (rule_id,), reasons)
        return StageResult(Outcome.ALLOW, (), reasons)


def default_stages() -> list[Any]:
    """Spec S-2 order: hard-deny first. The rules are read once per process (shared object)."""
    from hc.safety.hard_deny import HardDenyStage, default_rules  # hard_deny imports this module's peers
    from hc.safety.scope import ScopeStage

    return [HardDenyStage(default_rules()), ScopeStage(), AlwaysConfirmStage()]


__all__ = ["AlwaysConfirmStage", "IntentClass", "default_stages", "is_english"]
