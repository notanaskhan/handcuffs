"""Phase A (ADR 0081): whether the send class just runs for this action because the user's own words asked
for the send (hc.safety.asked, GateContext.asked). Only on the vision path (a CuView resolver): the line (AX)
path keeps its cards.

Never in a terminal, IDE or automation app (risk.toml [high_risk_app]): a Return there runs the typed line, so
"message Sam" must not let a typed command run. Callers apply it only to the send class (always_confirm.send,
name_floor.send / submit, a Return or line break that sends) and keep every other card and floor: money,
delete,
grant, unreadable facts, the structural search floors and the control-character Returns.
"""

from hc.core.action import Action
from hc.safety.asked import NOTE_RULE
from hc.safety.gate import GateContext


def send_runs(action: Action, ctx: GateContext) -> bool:
    if not ctx.asked.send_runs or getattr(ctx.resolver, "cu_step", None) is None:
        return False  # security pass MEDIUM: only the vision path (its 3 s hold, re-hit and budget)
    from hc.safety.risk import default_rules  # risk imports the gate's peers

    bundle = action.app.bundle_id.casefold()
    return not any(bundle == b or bundle.startswith(b + ".") for b in default_rules().high_risk)


__all__ = ["NOTE_RULE", "send_runs"]
