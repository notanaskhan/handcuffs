"""Every gate rule id, collected from the modules that own them (F044 rev 2 item 6).

`test_tiers.test_known_rule_ids_cover_every_rule_id_in_safety` scans hc/safety for rule-id literals, so a
new id that isn't named here fails a test instead of silently missing the tier property tests.
"""

from typing import Final

from hc.safety import fence_text, focus_moved, hard_deny, policy, private_mode, scope, stopped
from hc.safety.gate import INTERNAL_ERROR, VIEW_CHANGED
from hc.safety.labels import LABEL_RULES
from hc.safety.name_floor import NAME_FLOOR_RULES
from hc.safety.risk import MODEL_DENY, REVERSIBLE, RISK_RULES, UNSURE
from hc.safety.stages import ALWAYS_CONFIRM_RULES, NOTE_RULES

HARD_DENY_RULES: Final = frozenset(
    {hard_deny.SECURE, hard_deny.SELF, hard_deny.SYSTEM, hard_deny.NOT_ALLOWED}
    | {hard_deny.CREDENTIAL, hard_deny.UNPARSEABLE_KEYS}  # F187 (spec S-3)
)
DENY_RULES: Final = (
    HARD_DENY_RULES
    | LABEL_RULES
    | {fence_text.FENCE_TEXT, private_mode.PRIVATE, scope.CLAIM, scope.UNCLAIMED, stopped.STOPPED}
    | {focus_moved.FOCUS_MOVED, focus_moved.RECHECK_FAILED}  # F179 (c): refusals after a wait
    | {focus_moved.STALE_TARGET, focus_moved.UNREACHABLE}  # F050/F051: the per-step observe
    | {focus_moved.NO_FOCUS}  # interact: put focus found no editable focus
    | {INTERNAL_ERROR, "gate.no_stages", MODEL_DENY, VIEW_CHANGED}
    | {
        policy.DENY_PASSWORD_MANAGER,
        policy.DENY_PERMISSION_PROMPT,
        policy.DENY_CAPTCHA,
        policy.DENY_PAYMENT_STEP,
    }  # the policy table (docs/policy.md, ADR 0074)
)
# Every id a stage can return with CONFIRM_MUST. Since F187 risk.unsure is a note only (ADR 0055).
MUST_RULE_IDS: Final = (
    ALWAYS_CONFIRM_RULES
    | NAME_FLOOR_RULES
    | (RISK_RULES - {REVERSIBLE, MODEL_DENY, UNSURE})
    | {policy.OVERWRITE_ID}  # file-tools (ADR 0079)
)
# F187: ids that only ever ride on an allow as a `note:` reason (never a card).
KNOWN_RULE_IDS: Final = MUST_RULE_IDS | DENY_RULES | RISK_RULES | NOTE_RULES
