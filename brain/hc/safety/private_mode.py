"""Private mode stage (spec US-12, S-13; F042): only one app may be observed or acted on.

`ctx.private_app` is the one app, set once per session (hc.session.session). With it set, any action that
touches an app other than that one is denied with `deny.private_mode`: always deny, never confirm, so it
can't be approved past. A target whose identity the client never verified (no pid) fails closed, and a
`launch` must resolve to exactly the private app (F192 D7: `launch_target` resolves against that one app
only; a catalog in the context never widens it). Bundle ids compare exactly (no casefolding), here, in the
session's pre-check, in `may_observe_private` and in the Swift client: one rule everywhere.
Verbs that touch no app (hard_deny.EXEMPT) pass. Off (`private_app is None`) the stage allows everything.
"""

from hc.core.action import Action, Verb
from hc.safety.gate import GateContext, Outcome, StageResult
from hc.safety.hard_deny import EXEMPT, launch_target

PRIVATE = "deny.private_mode"
_OTHER = StageResult(Outcome.DENY, (PRIVATE,), ("other-app",))
_UNKNOWN = StageResult(Outcome.DENY, (PRIVATE,), ("identity-unknown",))


def may_observe_private(private_app: str | None, bundle_id: str) -> bool:
    """Whether `bundle_id` may be observed: always outside Private mode, else only the exact private app."""
    return private_app is None or (type(bundle_id) is str and bundle_id == private_app)


class PrivateModeStage:
    name = "private_mode"

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        private = ctx.private_app
        if private is None or action.verb in EXEMPT:
            return StageResult(Outcome.ALLOW)
        if action.app.bundle_id != private:
            return _OTHER
        if action.app.pid is None:
            return _UNKNOWN
        if action.verb is Verb.LAUNCH and launch_target(action, ctx)[0] != private:  # F192 D7: exact
            return _OTHER
        return StageResult(Outcome.ALLOW)


__all__ = ["PRIVATE", "PrivateModeStage", "may_observe_private"]
