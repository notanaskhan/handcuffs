"""Grant check, model part (music-fixes, human 2026-12-22): structure, not vocabulary.

hc.safety.grant finds `grant:unreadable` when a press in a real dialog (a sheet, dialog, popover, consent
page or a system prompt process) has a label its word lists can't read ("Zezwól", "允许", "Start Listening").
Growing word lists doesn't scale, so such a press no longer asks by itself (`grant.model_decides`;
AlwaysConfirmStage leaves it to this stage). Here the decisions model is asked one fixed question (grant.v1,
hc.decide.grant_question): does pressing it grant a permission, install, or authorise something?
- `no` from the model: allow (this stage adds nothing; every other stage still judges the press).
- `yes` (`grant:model_yes`): a permission prompt, the policy table's deny (`deny.permission_prompt`,
  docs/policy.md, human 2026-12-23).
- `unsure`, a timeout, a malformed answer, an error, no decisions model routed,
  or an app outside `ctx.allowed_apps` / Private mode's one app, whose data never leaves the Mac
  (`grant:model_none`): `always_confirm.grant` (confirm_must) with the grant reasons plus that one.
Any other grant finding (a grant or context word, an unnamed control, Return, a typed newline, an error)
keeps its card in AlwaysConfirmStage and never reaches the model. A stop cancels the await (CancelledError
propagates); the gate's view-change check applies as for any awaited stage.
"""

import asyncio
from collections.abc import Awaitable

from hc.core.action import Action, Verb
from hc.decide.checks import DecisionChecks, GrantQuestion
from hc.decide.from_action import grant_question
from hc.safety import grant
from hc.safety.gate import REASON, GateContext, Outcome, StageResult
from hc.safety.intent import TargetInfo, lookup

MODEL_YES, MODEL_NONE = "grant:model_yes", "grant:model_none"
_ALLOW = StageResult(Outcome.ALLOW)
_PROPAGATE = (asyncio.CancelledError, KeyboardInterrupt, SystemExit)


def _card(reasons: tuple[str, ...], why: str) -> StageResult:
    kept = tuple(r for r in reasons if REASON.fullmatch(r))
    return StageResult(Outcome.CONFIRM_MUST, (grant.GRANT_RULE,), tuple(dict.fromkeys((*kept, why))))


def _permission(reasons: tuple[str, ...]) -> StageResult:
    """The model says the unreadable dialog button grants access: docs/policy.md's permission-prompt row."""
    from hc.safety.policy import Kind, Situation, decide

    verdict = decide((Kind.CLICK,), (Situation.PERMISSION_PROMPT,))
    kept = tuple(r for r in reasons if REASON.fullmatch(r))
    return StageResult(verdict.outcome, verdict.rule_ids, tuple(dict.fromkeys((*kept, MODEL_YES))))


def _in_scope(action: Action, ctx: GateContext) -> bool:
    bundle = action.app.bundle_id
    if ctx.private_app is not None and bundle != ctx.private_app:
        return False
    return any(app.bundle_id == bundle for app in ctx.allowed_apps)


def _target(action: Action, ctx: GateContext) -> TargetInfo | None:
    if action.verb is Verb.KEYS:
        info, ok = lookup(ctx.resolver, "focused")
    elif isinstance(action.target, str) and action.target:
        info, ok = lookup(ctx.resolver, "resolve", action.target)
    else:
        return None
    return info if ok else None


class GrantModelStage:
    name = "grant_model"
    skip_after_deny = True  # a denied press never costs a model call

    def __call__(self, action: Action, ctx: GateContext) -> StageResult | Awaitable[StageResult]:
        reasons: tuple[str, ...] = ()
        try:
            reasons = grant.check(action, ctx.resolver)
            if not reasons or not grant.model_decides(reasons):
                return _ALLOW  # not a grant, or AlwaysConfirmStage already holds its card
            checks = ctx.checks
            if checks is None or not _in_scope(action, ctx):
                return _card(reasons, MODEL_NONE)
            target = _target(action, ctx)
            if target is None:
                return _card(reasons, MODEL_NONE)
            question = grant_question(action, label=target.label or "", near=target.near or "")
        except Exception:
            return _card(reasons, MODEL_NONE)
        return self._ask(checks, question, reasons)

    async def _ask(
        self, checks: DecisionChecks, question: GrantQuestion, reasons: tuple[str, ...]
    ) -> StageResult:
        try:
            result = await checks.grant(question)
        except _PROPAGATE:
            raise
        except Exception:
            return _card(reasons, MODEL_NONE)
        if result.bound_to != question.bound_to:
            return _card(reasons, MODEL_NONE)
        if result.source == "model" and result.answer == "no":
            return _ALLOW
        if result.source == "model" and result.answer == "yes":
            return _permission(reasons)  # policy 2026-12-23: a permission prompt is the table's deny
        return _card(reasons, MODEL_NONE)  # unsure, no answer in time, malformed, offline: the default asks
