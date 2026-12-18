"""Focus-change stage (F053, ADR 0037; plan § 5.1 step 2: a bring-forward is an action, a focus change).

Runs only for the runtime-only verb `bring_forward`; every other verb passes untouched. Most-restrictive-wins
still applies, so hard-deny, labels (Reads), scope and claims, Private mode, risk and the name floor judge a
bring-forward like any app-touching action, and this stage can only make the outcome stricter:
- no verified pid -> `deny focus_change.unverified` (never bring forward a process nobody verified);
- the agent's "ask before bringing apps forward" toggle on -> `confirm_must focus_change.ask_first`;
- otherwise allow (Q11: on by default, always disclosed by the run).
"""

from hc.core.action import Action, Verb
from hc.safety.gate import GateContext, Outcome, StageResult

ASK_FIRST = "focus_change.ask_first"
UNVERIFIED = "focus_change.unverified"
_ALLOW = StageResult(Outcome.ALLOW)


class FocusChangeStage:
    name = "focus_change"

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        if action.verb is not Verb.BRING_FORWARD:
            return _ALLOW
        if action.app.pid is None:
            return StageResult(Outcome.DENY, (UNVERIFIED,), ("focus:unverified_pid",))
        if ctx.ask_before_bring_forward is True:
            return StageResult(Outcome.CONFIRM_MUST, (ASK_FIRST,), ("focus:ask_first",))
        return _ALLOW
