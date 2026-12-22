"""Focus-change stage (F053, ADR 0037; plan § 5.1 step 2: a bring-forward is an action, a focus change).

Runs only for the runtime-only verb `bring_forward`; every other verb passes untouched. Most-restrictive-wins
still applies, so hard-deny, labels (Reads), scope and claims, Private mode, risk and the name floor judge a
bring-forward like any app-touching action, and this stage can only make the outcome stricter:
- no verified pid -> `deny focus_change.unverified` (never bring forward a process nobody verified);
- the agent's "ask before bringing apps forward" toggle on -> `confirm_must focus_change.ask_first`;
- otherwise allow (Q11: on by default, always disclosed by the run).
A `launch` brings the opened app to the front too (music-fixes, human 2026-12-22: "open X" shows X; the client
opens with `activates = true`), so the toggle asks first for a launch as well. A launch's app usually has no
pid yet, so only the toggle applies to it; launch rules, hard-deny and the rest still judge it as before.
"""

from hc.core.action import Action, Verb
from hc.safety.gate import GateContext, Outcome, StageResult

ASK_FIRST = "focus_change.ask_first"
UNVERIFIED = "focus_change.unverified"
_ALLOW = StageResult(Outcome.ALLOW)


class FocusChangeStage:
    name = "focus_change"

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        if action.verb is Verb.LAUNCH:
            return _ask_first() if ctx.ask_before_bring_forward is True else _ALLOW
        if action.verb is not Verb.BRING_FORWARD:
            return _ALLOW
        if action.app.pid is None:
            return StageResult(Outcome.DENY, (UNVERIFIED,), ("focus:unverified_pid",))
        if ctx.ask_before_bring_forward is True:
            return _ask_first()
        return _ALLOW


def _ask_first() -> StageResult:
    return StageResult(Outcome.CONFIRM_MUST, (ASK_FIRST,), ("focus:ask_first",))
