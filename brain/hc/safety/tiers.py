"""Confirmation tiers (F044, spec S-4/S-5, plan.md 5.4, Q6): which confirmations may use the heads-up tier.

A heads-up shows a short countdown (hc.session.confirm_types) with Cancel / Now and goes ahead when
it runs out. Only lower-risk decisions may use it. Every confirm_must class (send, delete, quit, spend,
credentials, newline text, the name floor, the risk stage's must rules, a model `ask`) waits for an
explicit Yes, and its expiry cancels.

`HEADS_UP_RULES` is an allowlist. A rule added later is must-tier until someone adds it here on purpose.
`tier_for` is heads-up only for a Live CONFIRM_HEADS_UP decision whose rule ids are all on the list. The
gate already lets the strictest outcome win, so this rule-id check is a second, independent layer.

`Proceed` says how a heads-up went ahead: the user pressed Now, or the countdown ran out. It lives here
because safety refuses a heads-up approval for any decision that isn't heads-up (hc.safety.tickets).
"""

from enum import StrEnum
from typing import Final

from hc.safety.gate import GateDecision, Mode, Outcome
from hc.safety.name_floor import NAME_FLOOR_RULES
from hc.safety.policy import OVERWRITE_ID
from hc.safety.risk import REVERSIBLE, RISK_RULES
from hc.safety.stages import ALWAYS_CONFIRM_RULES


class Tier(StrEnum):
    MUST = "must"  # waits for an explicit Yes; expiry cancels
    HEADS_UP = "heads_up"  # a countdown with Cancel / Now; expiry goes ahead


class Proceed(StrEnum):
    NOW = "now"  # the user pressed Now
    EXPIRY = "expiry"  # the countdown ran out with no answer


HEADS_UP_RULES: Final = frozenset({REVERSIBLE})
MUST_RULES: Final = ALWAYS_CONFIRM_RULES | NAME_FLOOR_RULES | (RISK_RULES - {REVERSIBLE}) | {OVERWRITE_ID}


def check_allowlist(allow: frozenset[str]) -> None:
    """Refuse a heads-up allowlist that names a must rule or a rule the risk stage doesn't make."""
    if not allow or not allow <= RISK_RULES or not allow.isdisjoint(MUST_RULES):
        raise RuntimeError("the heads-up allowlist may only hold the risk stage's heads-up rules")


check_allowlist(HEADS_UP_RULES)


def heads_up_rules(rule_ids: object) -> bool:
    """Whether these rule ids may be shown as a heads-up: a non-empty tuple, every id on the allowlist."""
    if type(rule_ids) is not tuple or not rule_ids:
        return False
    return all(type(r) is str and r in HEADS_UP_RULES for r in rule_ids)


def tier_for(decision: object) -> Tier:
    """HEADS_UP only for a gate-made Live CONFIRM_HEADS_UP decision with allowlisted rule ids; else MUST."""
    if (
        type(decision) is GateDecision
        and decision.mode is Mode.LIVE
        and decision.outcome is Outcome.CONFIRM_HEADS_UP
        and heads_up_rules(decision.rule_ids)
    ):
        return Tier.HEADS_UP
    return Tier.MUST
