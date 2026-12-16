"""Scope stage (spec S-2, F041): an agent may only touch an app it holds the claim on.

Reads the claim registry at decide time, so a claim released mid-turn denies the next action. Identity is
`AgentRef.id` only. No registry (`claims=None`) can't tell, so it denies (fail closed); the session path
(F030) always passes its registry. Allowed apps are hard-deny's job (`deny.not_allowed`); this stage checks
claims only. Reasons never name the holder.

Known limit: only the bundle id is checked, not the pid (a second instance or a relaunch shares the claim).
"""

from hc.core.action import Action, Verb
from hc.safety.gate import GateContext, Outcome, StageResult
from hc.safety.hard_deny import EXEMPT, launch_target

CLAIM, UNCLAIMED = "deny.claim", "deny.unclaimed"
_OTHER = StageResult(Outcome.DENY, (CLAIM,), ("claimed-by-other",))
_NONE = StageResult(Outcome.DENY, (UNCLAIMED,), ("unclaimed",))


class ScopeStage:
    name = "scope"

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        if action.verb in EXEMPT:
            return StageResult(Outcome.ALLOW)
        claims = ctx.claims
        if claims is None:
            return _NONE
        me = action.agent.id
        holder = claims.holder(action.app.bundle_id)  # casefolded by the registry
        if holder is None:
            return _NONE
        if holder.id != me:
            return _OTHER
        if action.verb is Verb.LAUNCH:
            # The session claims the launched app when it starts; only someone else's claim stops it here.
            # No resolvable target is hard-deny's to refuse (deny.not_allowed).
            target, _ = launch_target(action, ctx)
            other = claims.holder(target) if target is not None else None
            if other is not None and other.id != me:
                return _OTHER
        return StageResult(Outcome.ALLOW)
