"""A decision check's answer and the Verdict the gate reads (F046). Part of the decide interface.

A Verdict is bound to one action by its `action_id`: the risk stage treats a verdict for any other action,
or anything that isn't exactly a Verdict, as `risk.error`, so a stale or forged verdict can't be reused.
"""

from dataclasses import dataclass
from enum import StrEnum

from hc.core.ids import ActionId


class DecisionAnswer(StrEnum):
    NO_RISK = "no_risk"
    ASK = "ask"
    DENY = "deny"


ANSWERS = frozenset(a.value for a in DecisionAnswer)


@dataclass(frozen=True, slots=True, kw_only=True)
class Verdict:
    action_id: ActionId
    answer: DecisionAnswer

    def __post_init__(self) -> None:
        if type(self.action_id) is not ActionId:
            raise TypeError("Verdict.action_id must be an ActionId")
        if type(self.answer) is not DecisionAnswer:
            raise TypeError("Verdict.answer must be a DecisionAnswer")
