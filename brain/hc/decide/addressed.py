"""AddressedQuestion: was this utterance meant for this agent? (F092, ADR 0018). Part of the decide interface.

Built only here (`addressed_question`), from the agent's own ref, the other agents' names and the utterance.
Names are user-chosen profile data, never personality; the utterance is a transcript or typed text. Both are
untrusted: they are capped here and fenced by `prompts/decision_checks.py` before any model sees them. There
is no screen text. Each question gets its own `question_id`, which its result carries (a stale result for
another question is refused by the consumer, as F046's Verdict is by the gate).
"""

import re
import secrets
from dataclasses import dataclass, field

from hc.core.ids import AgentId, TurnId
from hc.core.refs import AgentRef, AppRef, require
from hc.decide.answers import TEMPLATE_ADDRESSED

NAME_MAX = 40
OTHER_NAMES_MAX = 8
UTTERANCE_MAX = 300
QUESTION_ID = re.compile(r"q_[0-9a-f]{24}")


def new_question_id() -> str:
    return f"q_{secrets.token_hex(12)}"


@dataclass(frozen=True, slots=True, kw_only=True)
class AddressedQuestion:
    question_id: str
    agent: AgentId
    turn: TurnId | None
    app: AppRef
    agent_name: str
    other_names: tuple[str, ...]
    utterance: str
    push_to_talk: bool
    template: str = field(default=TEMPLATE_ADDRESSED, init=False)

    def __post_init__(self) -> None:
        if type(self.question_id) is not str or not QUESTION_ID.fullmatch(self.question_id):
            raise ValueError("AddressedQuestion.question_id must be a minted question id")
        require(self.agent, AgentId, "AddressedQuestion.agent")
        if self.turn is not None:
            require(self.turn, TurnId, "AddressedQuestion.turn")
        require(self.app, AppRef, "AddressedQuestion.app")
        require(self.agent_name, str, "AddressedQuestion.agent_name")
        require(self.utterance, str, "AddressedQuestion.utterance")
        if type(self.push_to_talk) is not bool:
            raise TypeError("AddressedQuestion.push_to_talk must be a bool")
        if type(self.other_names) is not tuple or not all(type(n) is str for n in self.other_names):
            raise TypeError("AddressedQuestion.other_names must be a tuple of str")
        object.__setattr__(self, "agent_name", self.agent_name[:NAME_MAX])
        names = tuple(n[:NAME_MAX] for n in self.other_names[:OTHER_NAMES_MAX])
        object.__setattr__(self, "other_names", names)
        object.__setattr__(self, "utterance", self.utterance[:UTTERANCE_MAX])

    @property
    def action_id(self) -> None:
        return None  # not about an action: spans carry no action id

    @property
    def bound_to(self) -> str:
        return self.question_id


def addressed_question(
    *, agent: AgentRef, app: AppRef, turn: TurnId | None, other_names: tuple[str, ...], utterance: str,
    push_to_talk: bool,
) -> AddressedQuestion:  # fmt: skip
    require(agent, AgentRef, "agent")
    return AddressedQuestion(question_id=new_question_id(), agent=agent.id, turn=turn, app=app,
                             agent_name=agent.name, other_names=tuple(other_names), utterance=utterance,
                             push_to_talk=push_to_talk)  # fmt: skip
