"""Types for must-approve confirmations (F043, spec S-5, plan.md 5.4).

A ConfirmRequest carries the gate decision it asks about; a ConfirmResult is either Approved (bound to that
exact action_id + decision_id, so F037 issues a ticket for nothing else) or Cancelled with a reason. What
the planner hears back is a fixed string per outcome, never screen text.
"""

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import Final, Protocol

from hc.core.ids import ActionId, TurnId
from hc.core.refs import AgentRef, AppRef, require

TIMEOUT_S: Final = 30.0  # spec S-5 / plan Q6. A constant on purpose: no config or model output changes it.
_DECISION_ID = re.compile(r"dec_[A-Za-z0-9_-]{1,64}")
_RULE_ID = re.compile(r"[a-z_]+\.[a-z0-9_]+")


class CancelReason(StrEnum):
    DECLINED = "declined"  # the user answered n / N
    TIMEOUT = "timeout"  # no answer within TIMEOUT_S
    OTHER_INPUT = "other_input"  # any other answer, end of input, or an over-long line
    OTHER = "other"  # no terminal to ask on, text too large to review, or the prompter failed
    STOPPED = "stopped"  # global stop (F034) or the submitter was cancelled


class TurnOutcome(StrEnum):
    PROCEED = "proceed"
    DECLINED = "declined"  # the session discards the rest of the turn (F067/F068 act on it)
    STOPPED = "stopped"


class NoAnswer(Enum):
    EOF = "eof"
    TOO_LONG = "too_long"
    UNAVAILABLE = "unavailable"  # stdin is not a terminal


Answer = bytes | NoAnswer  # bytes: the raw line as read, with its trailing b"\n" if one came


class Prompter(Protocol):
    async def ask(self, show: Callable[[int], str]) -> Answer:
        """Show `show(columns)` (already escaped, fitted to the terminal width) and return the one line
        typed for it. Must be cancellable."""
        ...

    def notice(self, line: str) -> None:
        """Show a fixed status line (timed out, stopped, too large)."""
        ...


class AsyncClock(Protocol):
    async def sleep(self, seconds: float) -> None: ...


class LoopClock:
    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


_FEEDBACK = {
    CancelReason.DECLINED: "user declined",
    CancelReason.OTHER_INPUT: "user declined",
    CancelReason.TIMEOUT: "confirmation timed out",
    CancelReason.OTHER: "confirmation unavailable",
    CancelReason.STOPPED: "stopped",
}


@dataclass(frozen=True, slots=True, kw_only=True)
class ConfirmRequest:
    agent: AgentRef
    app: AppRef
    target_label: str  # untrusted (screen text)
    text: str  # untrusted; shown verbatim, escaped
    action_id: ActionId
    decision_id: str
    rule_ids: tuple[str, ...]
    turn_id: TurnId  # a decline drops this agent's other requests from the same turn

    def __post_init__(self) -> None:
        require(self.agent, AgentRef, "ConfirmRequest.agent")
        require(self.app, AppRef, "ConfirmRequest.app")
        require(self.target_label, str, "ConfirmRequest.target_label")
        require(self.text, str, "ConfirmRequest.text")
        require(self.action_id, ActionId, "ConfirmRequest.action_id")
        require(self.turn_id, TurnId, "ConfirmRequest.turn_id")
        require(self.decision_id, str, "ConfirmRequest.decision_id")
        if not _DECISION_ID.fullmatch(self.decision_id):
            raise ValueError("ConfirmRequest.decision_id must be dec_ + 1-64 of A-Za-z0-9_-")
        require(self.rule_ids, tuple, "ConfirmRequest.rule_ids")
        if not all(type(r) is str and _RULE_ID.fullmatch(r) for r in self.rule_ids):
            raise ValueError("ConfirmRequest.rule_ids must be rule ids like confirm.send")


@dataclass(frozen=True, slots=True)
class Approved:
    action_id: str
    decision_id: str

    @property
    def turn_outcome(self) -> TurnOutcome:
        return TurnOutcome.PROCEED

    def planner_feedback(self) -> str:
        return "user approved"


@dataclass(frozen=True, slots=True)
class Cancelled:
    reason: CancelReason

    @property
    def turn_outcome(self) -> TurnOutcome:
        return TurnOutcome.STOPPED if self.reason is CancelReason.STOPPED else TurnOutcome.DECLINED

    def planner_feedback(self) -> str:
        return _FEEDBACK[self.reason]


ConfirmResult = Approved | Cancelled


def judge(request: ConfirmRequest, answer: object) -> ConfirmResult:
    """Only a line that is exactly `y` or `Y` (plus one trailing newline) approves; `n`/`N` declines."""
    if type(answer) is NoAnswer:
        reason = CancelReason.OTHER if answer is NoAnswer.UNAVAILABLE else CancelReason.OTHER_INPUT
        return Cancelled(reason)
    if type(answer) is not bytes:
        return Cancelled(CancelReason.OTHER)
    line = answer[:-1] if answer.endswith(b"\n") else answer
    if line in (b"y", b"Y"):
        return Approved(request.action_id, request.decision_id)
    if line in (b"n", b"N"):
        return Cancelled(CancelReason.DECLINED)
    return Cancelled(CancelReason.OTHER_INPUT)
