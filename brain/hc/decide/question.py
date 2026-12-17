"""DecisionQuestion: a fixed template id plus data about one action (F046). Part of the decide interface.
Built in production only by `decide.from_action.risk_question` (F092: one helper reads the Action).

The question holds no instructions for the model. `summary`, `target` and the app name are untrusted text
(from the planner and the screen): they are capped here, and `prompts/decision.py` fences them before
anything reaches a model. Verb and intent are our own enums.
"""

from dataclasses import dataclass

from hc.core.action import IntentClass, Verb
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AppRef, require
from hc.decide.answers import TEMPLATE_RISK

TEMPLATES = frozenset(
    {TEMPLATE_RISK}
)  # DecisionQuestion is the risk question; the others have their own types
SUMMARY_MAX = 300
TARGET_MAX = 200


@dataclass(frozen=True, slots=True, kw_only=True)
class DecisionQuestion:
    action_id: ActionId
    agent: AgentId
    turn: TurnId | None
    app: AppRef
    verb: Verb
    intent: IntentClass | None
    summary: str = ""
    target: str = ""
    template: str = TEMPLATE_RISK

    def __post_init__(self) -> None:
        require(self.action_id, ActionId, "DecisionQuestion.action_id")
        require(self.agent, AgentId, "DecisionQuestion.agent")
        if self.turn is not None:
            require(self.turn, TurnId, "DecisionQuestion.turn")
        require(self.app, AppRef, "DecisionQuestion.app")
        require(self.verb, Verb, "DecisionQuestion.verb")
        if self.intent is not None:
            require(self.intent, IntentClass, "DecisionQuestion.intent")
        require(self.summary, str, "DecisionQuestion.summary")
        require(self.target, str, "DecisionQuestion.target")
        require(self.template, str, "DecisionQuestion.template")
        if self.template not in TEMPLATES:
            raise ValueError("DecisionQuestion.template must be a fixed template id")
        object.__setattr__(self, "summary", self.summary[:SUMMARY_MAX])
        object.__setattr__(self, "target", self.target[:TARGET_MAX])

    @property
    def bound_to(self) -> str:
        return str(self.action_id)
