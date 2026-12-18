"""Gate stages that exist so far. Order and owners: hard-deny (F018), fence text (F047), permission labels
(F040), scope / allowed apps (F041), private mode (F042), focus change (F053), always-confirm (F038, this
file; F137 adds the
grant class from hc.safety.grant), risk
(F045/F046), risk_model (F092: the decisions-model part of the risk check), name floor (F039).
default_stages() grows with them.
"""

import re
from typing import Any

from hc.core.action import Action, IntentClass, Verb
from hc.safety import grant
from hc.safety.gate import REASON, GateContext, Outcome, StageResult
from hc.safety.intent import ALWAYS_CONFIRM, LINE_BREAKS, PRESS_KEYS, TYPE_KEYS, classify
from hc.safety.search_return import OMNIBOX_RETURN, SEARCH_RETURN, keeps_send_card

ALWAYS_CONFIRM_RULES = frozenset(
    {f"always_confirm.{c.value}" for c in ALWAYS_CONFIRM}
    | {"always_confirm.newline", "always_confirm.uncertain"}
    | {"always_confirm.non_english_ui", "always_confirm.non_english_field"}
    | {grant.GRANT_RULE}  # F137: consent and execute controls (Allow, Run, Install, Open on a sheet...)
)
_NEWLINE_ONLY = frozenset({"newline-in-text", "verb:put"})  # reasons that alone mean "typed text has a break"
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
    if SEARCH_RETURN in reasons:  # F186 D5: a native search field in an app whose UI language isn't English
        return "always_confirm.non_english_field"
    return None  # OMNIBOX_RETURN: its pin holds the browser's English label


class AlwaysConfirmStage:
    """Classifies the action itself (never trusts Action.intent) and asks whenever the classifier says so."""

    name = "always_confirm"

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        result = classify(action, ctx.resolver)
        reasons = tuple(r for r in result.reasons if REASON.fullmatch(r))
        rules: list[str] = []
        if result.needs_confirm and result.intent in ALWAYS_CONFIRM:
            rules.append(f"always_confirm.{result.intent.value}")
        if _search(result.reasons) and keeps_send_card(ctx.labels, action.agent):
            rules.append("always_confirm.send")  # F186 D2 (L21): with Sends on, today's card stays
        newline = _has_line_break(action)
        if newline:
            rules.append("always_confirm.newline")
        newline_only = newline and set(result.reasons) <= _NEWLINE_ONLY
        if result.needs_confirm and result.intent not in ALWAYS_CONFIRM and not newline_only:
            rules.append("always_confirm.uncertain")
        granted = grant.check(action, ctx.resolver)  # independent of the classifier's single class
        if granted:
            rules.append(grant.GRANT_RULE)
            reasons += tuple(r for r in granted if REASON.fullmatch(r))
        if not is_english(ctx.ui_language) and not (set(rules) - {"always_confirm.newline"}):
            rule_id = _non_english_rule(action, result.reasons)
            if rule_id is not None:
                rules.append(rule_id)
        if rules:
            return StageResult(Outcome.CONFIRM_MUST, tuple(rules), reasons)
        return StageResult(Outcome.ALLOW, (), reasons)


def _search(reasons: tuple[str, ...]) -> bool:
    return SEARCH_RETURN in reasons or OMNIBOX_RETURN in reasons


def _has_line_break(action: Action) -> bool:
    """Typed text with a line break can submit or send; scanned in full, not the capped prefix."""
    if action.verb is not Verb.PUT:
        return False
    return any(c in LINE_BREAKS for c in str(action.args.get("text", "")))


def default_stages() -> list[Any]:
    """Spec S-2 order: hard-deny first. The rules are read once per process (shared object)."""
    from hc.safety.fence_text import FenceTextStage
    from hc.safety.focus_change import FocusChangeStage
    from hc.safety.hard_deny import HardDenyStage, default_rules  # hard_deny imports this module's peers
    from hc.safety.label_stage import LabelStage
    from hc.safety.name_floor import NameFloorStage
    from hc.safety.pre_undo import PreUndoTypingStage
    from hc.safety.private_mode import PrivateModeStage
    from hc.safety.risk import RiskStage
    from hc.safety.risk import default_rules as risk_rules
    from hc.safety.risk_model import RiskModelStage
    from hc.safety.scope import ScopeStage

    # Risk (F045/F046) sits right after always-confirm and right before the floor; the floor stays last.
    # Fence text (F047 Rev 4) sits right after hard-deny, then permission labels (F040). The risk stage keeps
    # per-turn memory, so build one Gate from this list per session and reuse it (F030).
    # Private mode (F042) sits with labels, scope and claims (spec S-2) and only ever denies.
    # risk_model (F092) is stage 4's model call, right after the heuristics; skipped once anything denied.
    # Focus change (F053) sits right after private mode: a bring-forward is judged as a focus change.
    # Pre-undo typing (F062, temporary until F063) sits right after scope, in group 2: it only ever denies.
    return [HardDenyStage(default_rules()), FenceTextStage(), LabelStage(), ScopeStage(),
            PreUndoTypingStage(), PrivateModeStage(), FocusChangeStage(), AlwaysConfirmStage(),
            RiskStage(risk_rules()), RiskModelStage(), NameFloorStage()]  # fmt: skip


__all__ = ["ALWAYS_CONFIRM_RULES", "AlwaysConfirmStage", "IntentClass", "default_stages", "is_english"]
