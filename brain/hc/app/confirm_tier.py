"""F153 (ADR 0053): the pop-up's tier policy. The only production place a heads-up confirmation can be asked
for: `hc.cli.app_tasks` passes it to LiveConfirm with the pop-up's AppPrompter queue (guardrail G-C5).
The terminal (`hc run`) keeps `live_confirm.must_only`. ConfirmRequest and ConfirmQueue.confirm re-check the
allowlist and the decision's tier themselves.
"""

from hc.safety.gate import GateDecision
from hc.safety.tiers import Tier, tier_for


def pop_up_tier(decision: GateDecision) -> Tier:
    return tier_for(decision)
