"""The confirmation pop-up's app → brain messages (F153, app channel 1.3, ADR 0053).

- `confirm_view{card, state}`: the app's panel for that card is on screen (`shown`) or no longer visible
  (`hidden`: occluded, screen locked, ordered out by anything but a close).
- `confirm_reply{card, action_id, decision_id, answer}`: the one answer the panel's own buttons (or the app's
  must-approve expiry) gave for that card. It is only ever judged by the brain's ConfirmQueue, through
  hc.app.prompter; nothing here approves anything.

Decoding is strict like every other app message (hc.app.channel): exact keys, ids by pattern, closed enums. A
bad line is a ChannelError, and the tree ends (fail closed).
"""

import re
from dataclasses import dataclass
from typing import Any, Final, Literal

CARD_ID = re.compile(r"cnf_[A-Za-z0-9]{20}")
ACTION_ID = re.compile(r"act_[A-Za-z0-9_-]{1,64}")
DECISION_ID = re.compile(r"dec_[A-Za-z0-9_-]{1,64}")
ViewState = Literal["shown", "hidden"]
ReplyAnswer = Literal["yes", "no", "now", "cancel", "expired"]
VIEW_STATES: Final = ("shown", "hidden")
ANSWERS: Final = ("yes", "no", "now", "cancel", "expired")


@dataclass(frozen=True, slots=True)
class ConfirmView:
    card: str
    state: ViewState


@dataclass(frozen=True, slots=True)
class ConfirmReply:
    card: str
    action_id: str
    decision_id: str
    answer: ReplyAnswer


def _id(value: Any, pattern: re.Pattern[str], where: str, error: type[ValueError]) -> str:
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise error(f"{where}: not a valid id")
    return value


def decode_view(body: dict[str, Any], error: type[ValueError]) -> ConfirmView:
    card = _id(body["card"], CARD_ID, "confirm_view.card", error)
    state = body["state"]
    if state not in VIEW_STATES:
        raise error("confirm_view.state: unknown")
    return ConfirmView(card=card, state=state)


def decode_reply(body: dict[str, Any], error: type[ValueError]) -> ConfirmReply:
    card = _id(body["card"], CARD_ID, "confirm_reply.card", error)
    action_id = _id(body["action_id"], ACTION_ID, "confirm_reply.action_id", error)
    decision_id = _id(body["decision_id"], DECISION_ID, "confirm_reply.decision_id", error)
    answer = body["answer"]
    if answer not in ANSWERS:
        raise error("confirm_reply.answer: unknown")
    return ConfirmReply(card=card, action_id=action_id, decision_id=decision_id, answer=answer)
