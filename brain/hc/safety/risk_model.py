"""Risk check, model part: gate stage 4's decisions-model call (spec S-2, F092; ADR 0007, ADR 0018).

Since F187 it is the last stage and the gate runs it only once an earlier stage asked confirm_must
(`only_after_card`, ADR 0055 § 5): never for a just-runs action, so it can't add a card to one; on a one-tap
action its `ask`, timeout or malformed answer leaves the card as it is and its `deny` denies. It is the
one async stage; the gate awaits it under STAGE_TIMEOUT_S, and DecisionChecks refuses a timeout that
wouldn't end well inside that. `skip_after_deny`: the gate doesn't run it once an earlier stage denied
(hard-deny, fence text, labels, scope, private mode), so a denied action never costs a model call.

- `ctx.checks` None, or no decisions model routed -> ALLOW, no await: exactly the F045 outcome (Q9 default).
- An exempt verb (say, ask, done, fail, wait) or a bring-forward (F053, a focus change) -> ALLOW, no call.
- An app outside `ctx.allowed_apps`, or another bundle than Private mode's one app -> `risk.model_ask`
  with no call: nothing about that app leaves the Mac (scope or private mode denies it anyway).
- A put whose target the resolver can't confirm (unknown ref, or the lookup failed) -> `risk.model_ask` with
  no call: its typed text is treated like a secure field's and never leaves the Mac (security review LOW 3).
- Otherwise: one DecisionQuestion from the one helper (decide.from_action.risk_question): the classifier's
  intent (never Action.intent) and the resolver's label (plus `near` only for an unnamed control; never a
  value; a secure target hides typed text). The Verdict maps through risk.verdict_result: no_risk adds
  nothing, ask -> `risk.model_ask` (must), deny -> `risk.model_deny`; a timeout, malformed answer or error
  is already `ask` (ADR 0007). Anything raised here but cancellation -> `risk.error` (must).
The gate combines most-restrictive, so nothing this stage says can lower another stage's outcome. A stop
cancels the await (CancelledError propagates); a halt alone lets the check end, and the dispatcher's
post-decide stop check then refuses.
"""

import asyncio
from collections.abc import Awaitable

from hc.core.action import Action, Verb
from hc.decide.checks import DecisionChecks
from hc.decide.from_action import TargetText, risk_question
from hc.decide.question import DecisionQuestion
from hc.safety.gate import GateContext, Outcome, StageResult
from hc.safety.hard_deny import EXEMPT
from hc.safety.intent import TargetInfo, classify, is_named, lookup
from hc.safety.risk import ERROR, MODEL_ASK, verdict_result

_ALLOW = StageResult(Outcome.ALLOW)
_ASK = StageResult(Outcome.CONFIRM_MUST, (MODEL_ASK,), ("risk:model_ask",))
_ERROR = StageResult(Outcome.CONFIRM_MUST, (ERROR,), ("risk:error",))
_TARGETED = frozenset({Verb.TAP, Verb.PUT, Verb.PICK})
_PROPAGATE = (asyncio.CancelledError, KeyboardInterrupt, SystemExit)


def _text(info: TargetInfo | None) -> TargetText:
    if info is None:
        return TargetText()
    near = "" if is_named(info) else (info.near or "")
    return TargetText(label=info.label or "", near=near, secure=info.secure is True)


def _target(action: Action, ctx: GateContext) -> TargetText | None:
    """The resolver's text for the target; None for a put whose target can't be confirmed."""
    if action.verb in _TARGETED and isinstance(action.target, str):
        info, ok = lookup(ctx.resolver, "resolve", action.target)
    elif action.verb is Verb.KEYS:
        info, ok = lookup(ctx.resolver, "focused")
    else:
        return TargetText()
    if action.verb is Verb.PUT and (not ok or info is None):
        return None
    return _text(info if ok else None)


def _in_scope(action: Action, ctx: GateContext) -> bool:
    bundle = action.app.bundle_id
    if ctx.private_app is not None and bundle != ctx.private_app:
        return False
    return any(app.bundle_id == bundle for app in ctx.allowed_apps)


class RiskModelStage:
    name = "risk_model"
    skip_after_deny = True
    only_after_card = True  # F187 (ADR 0055 § 5): consulted only for an action already holding a card

    def __call__(self, action: Action, ctx: GateContext) -> StageResult | Awaitable[StageResult]:
        try:
            checks = ctx.checks
            if checks is None or not checks.routed:
                return _ALLOW
            if type(action.verb) is Verb and action.verb in (*EXEMPT, Verb.BRING_FORWARD):
                return _ALLOW  # F053: a focus change has no target to ask a model about
            if not _in_scope(action, ctx):
                return _ASK
            target = _target(action, ctx)
            if target is None:
                return _ASK
            intent = classify(action, ctx.resolver).intent
            question = risk_question(action, intent=intent, target=target)
        except Exception:
            return _ERROR
        return self._ask(checks, question)

    async def _ask(self, checks: DecisionChecks, question: DecisionQuestion) -> StageResult:
        try:
            verdict = await checks.risky(question)
            return _ALLOW if verdict is None else verdict_result(verdict, question.action_id)
        except _PROPAGATE:
            raise
        except Exception:
            return _ERROR
