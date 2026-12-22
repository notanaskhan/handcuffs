"""GrantQuestion: does pressing this control in a real dialog grant something? (grant.v1; music-fixes, human
2026-12-22). Part of the decide interface.

Asked only for a press the grant check couldn't read (`grant:unreadable` in a sheet, dialog, popover, consent
page or system prompt; hc.safety.grant_model). It holds the ids, the app, the verb and the control's label and
the dialog's text near it, all untrusted and capped here; `prompts/decision_checks.py` fences them. No value,
no typed text, no task.
"""

from dataclasses import dataclass, field

from hc.core.action import Verb
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AppRef, require
from hc.decide.answers import TEMPLATE_GRANT

LABEL_MAX = 120
NEAR_MAX = 200


@dataclass(frozen=True, slots=True, kw_only=True)
class GrantQuestion:
    action_id: ActionId
    agent: AgentId
    turn: TurnId | None
    app: AppRef
    verb: Verb
    label: str
    near: str = ""
    template: str = field(default=TEMPLATE_GRANT, init=False)

    def __post_init__(self) -> None:
        require(self.action_id, ActionId, "GrantQuestion.action_id")
        require(self.agent, AgentId, "GrantQuestion.agent")
        if self.turn is not None:
            require(self.turn, TurnId, "GrantQuestion.turn")
        require(self.app, AppRef, "GrantQuestion.app")
        require(self.verb, Verb, "GrantQuestion.verb")
        require(self.label, str, "GrantQuestion.label")
        require(self.near, str, "GrantQuestion.near")
        object.__setattr__(self, "label", self.label[:LABEL_MAX])
        object.__setattr__(self, "near", self.near[:NEAR_MAX])

    @property
    def bound_to(self) -> str:
        return str(self.action_id)
