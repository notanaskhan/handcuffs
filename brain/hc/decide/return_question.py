"""ReturnQuestion: does a plain Return in this text field only search, or may it send or change something?
(return.v1; return-smart, human 2026-12-23, ADR 0072). Part of the decide interface.

Asked only for a Return the structure couldn't place (`hc.safety.search_return.ambiguous_return`: a
single-line field with no search structure, or a text area that autocompletes; hc.safety.return_model). It
holds the ids, the app, our own facts about the field (its kind, whether it is in a web page, whether its AX
says it autocompletes) and, all untrusted and capped here, the field's label, the text near it and the window
title. `prompts/decision_checks.py` fences them. No value, no typed text, no task.
"""

from dataclasses import dataclass, field

from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AppRef, require
from hc.decide.answers import TEMPLATE_RETURN

LABEL_MAX = 120
NEAR_MAX = 200
TITLE_MAX = 120
KINDS = frozenset({"text field", "combo box", "text area"})


@dataclass(frozen=True, slots=True, kw_only=True)
class ReturnQuestion:
    action_id: ActionId
    agent: AgentId
    turn: TurnId | None
    app: AppRef
    kind: str  # one of KINDS (ours)
    web_page: bool  # ours: the field is in a web page
    autocompletes: bool | None  # ours; None: unknown
    label: str
    near: str = ""
    title: str = ""
    template: str = field(default=TEMPLATE_RETURN, init=False)

    def __post_init__(self) -> None:
        require(self.action_id, ActionId, "ReturnQuestion.action_id")
        require(self.agent, AgentId, "ReturnQuestion.agent")
        if self.turn is not None:
            require(self.turn, TurnId, "ReturnQuestion.turn")
        require(self.app, AppRef, "ReturnQuestion.app")
        if self.kind not in KINDS:
            raise ValueError("ReturnQuestion.kind must be one of KINDS")
        auto = self.autocompletes
        if type(self.web_page) is not bool or not (auto is None or type(auto) is bool):
            raise TypeError("ReturnQuestion facts must be bools")
        for name in ("label", "near", "title"):
            require(getattr(self, name), str, f"ReturnQuestion.{name}")
        object.__setattr__(self, "label", self.label[:LABEL_MAX])
        object.__setattr__(self, "near", self.near[:NEAR_MAX])
        object.__setattr__(self, "title", self.title[:TITLE_MAX])

    @property
    def bound_to(self) -> str:
        return str(self.action_id)
