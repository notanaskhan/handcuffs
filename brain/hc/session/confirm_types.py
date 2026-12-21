"""Types for must-approve confirmations (F043, spec S-5, plan.md 5.4).

A ConfirmRequest carries the gate decision it asks about; a ConfirmResult is Approved (the user typed y),
HeadsUpApproved (F044: a heads-up went ahead, by Now or countdown expiry) or Cancelled with a reason. Both
approvals are bound to that exact action_id + decision_id, so F037 issues a ticket for nothing else, and
safety accepts a HeadsUpApproved only for a heads-up decision. What the planner hears back is a fixed string
per outcome, never screen text.

The trusted card fields (F138) are derived here, never passed in: `action_line` and `why` (confirm_fields)
from the decided `action` and the rule ids, and `text` (what would be typed, picked or launched) from the
action too. Only `target_label` is caller-supplied (a screen label, untrusted, shown escaped).

A request's tier is MUST unless it says HEADS_UP, and HEADS_UP is refused unless every rule id is on the
heads-up allowlist (hc.safety.tiers): a must decision can never be shown as a heads-up.
"""

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from typing import Final, Protocol

from hc.core.action import Action
from hc.core.ids import ActionId, TurnId
from hc.core.refs import AgentRef, AppRef, require
from hc.safety.tiers import Proceed, Tier, heads_up_rules
from hc.session.confirm_fields import ActionLine, Why, action_line, free_text, why_for

TIMEOUT_S: Final = 30.0  # spec S-5 / plan Q6. A constant on purpose: no config or model output changes it.
COUNTDOWN_S: Final = 3.0  # heads-up countdown (plan 5.4, Q6); starts when the card is on screen
SHOW_LIMIT_S: Final = 2.0  # a heads-up card not on screen by then is cancelled
JUMP_SLACK_S: Final = 1.0  # a countdown that took longer than COUNTDOWN_S + this (a suspend) cancels
_DECISION_ID = re.compile(r"dec_[A-Za-z0-9_-]{1,64}")
_RULE_ID = re.compile(r"[a-z_]+\.[a-z0-9_]+")


class CancelReason(StrEnum):
    DECLINED = "declined"  # the user answered n / N
    TIMEOUT = "timeout"  # no answer within TIMEOUT_S
    OTHER_INPUT = "other_input"  # any other answer, end of input, or an over-long line
    OTHER = "other"  # no terminal to ask on, text too large to review, or the prompter failed
    STOPPED = "stopped"  # global stop (F034) or the submitter was cancelled
    REPLACED = "replaced"  # F185: a new task replaced the one this card belonged to (never approved)


class TurnOutcome(StrEnum):
    PROCEED = "proceed"
    DECLINED = "declined"  # the session discards the rest of the turn (F067/F068 act on it)
    STOPPED = "stopped"


class NoAnswer(Enum):
    EOF = "eof"
    TOO_LONG = "too_long"
    UNAVAILABLE = "unavailable"  # stdin is not a terminal
    EARLY = "early"  # heads-up: a line was entered during the dwell, before the card could be read


class PanelAnswer(StrEnum):
    """F153: the confirmation pop-up's typed answers (hc.app.prompter only; never bytes, never voice)."""

    YES = "yes"
    NO = "no"
    NOW = "now"
    CANCEL = "cancel"
    EXPIRED = "expired"  # the app's own must-approve expiry; never stands in for the brain's countdown


Answer = bytes | NoAnswer | PanelAnswer  # bytes: the raw terminal line, with its trailing b"\n" if one came


class Prompter(Protocol):
    async def ask(self, show: Callable[[int], str], request: ConfirmRequest) -> Answer:
        """Show `show(columns)` (already escaped, fitted to the terminal width) and return the one line
        typed for it. `request` (F153) is the card's own request, for a surface that renders the fields
        itself (the app's pop-up); a terminal ignores it. Must be cancellable."""
        ...

    async def countdown(
        self, show: Callable[[int], str], shown: Callable[[], None], request: ConfirmRequest
    ) -> Answer:
        """Heads-up (F044): show the card, call `shown()` once it is all on screen, then return the one line
        typed for it (NoAnswer.EARLY for a line entered during the dwell). Must be cancellable; the queue
        runs the countdown."""
        ...

    def visible(self) -> bool:
        """Heads-up expiry check: the card's terminal is still open, ours, and in the foreground."""
        ...

    def notice(self, line: str) -> None:
        """Show a fixed status line (timed out, stopped, too large)."""
        ...


class AsyncClock(Protocol):
    async def sleep(self, seconds: float) -> None: ...

    def monotonic(self) -> float: ...


class LoopClock:
    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    def monotonic(self) -> float:
        return time.monotonic()


_FEEDBACK = {
    CancelReason.DECLINED: "user declined",
    CancelReason.OTHER_INPUT: "user declined",
    CancelReason.TIMEOUT: "confirmation timed out",
    CancelReason.OTHER: "confirmation unavailable",
    CancelReason.STOPPED: "stopped",
}
_PROCEEDED = {Proceed.NOW: "user said go ahead now", Proceed.EXPIRY: "went ahead after the heads-up"}


@dataclass(frozen=True, slots=True, kw_only=True)
class ConfirmRequest:
    agent: AgentRef
    app: AppRef
    target_label: str  # untrusted (screen text)
    action: Action  # the decided action itself (F138): the source of the trusted line and the text
    action_id: ActionId
    decision_id: str
    rule_ids: tuple[str, ...]
    turn_id: TurnId  # a decline drops this agent's other requests from the same turn
    tier: Tier = Tier.MUST  # HEADS_UP only for allowlisted rule ids (F044)
    text: str = field(init=False)  # untrusted; the action's free text, shown verbatim, escaped
    action_line: ActionLine = field(init=False)  # trusted (F138)
    why: tuple[Why, ...] = field(init=False)  # trusted (F044/F138)

    def __post_init__(self) -> None:
        require(self.agent, AgentRef, "ConfirmRequest.agent")
        require(self.app, AppRef, "ConfirmRequest.app")
        require(self.target_label, str, "ConfirmRequest.target_label")
        require(self.action_id, ActionId, "ConfirmRequest.action_id")
        if type(self.action) is not Action:
            raise TypeError("ConfirmRequest.action must be an Action")
        if self.action.id != self.action_id:
            raise ValueError("ConfirmRequest.action is not the action this request is about")
        if self.action.agent.id != self.agent.id:
            raise ValueError("ConfirmRequest.action is from another agent")
        if self.action.app.bundle_id != self.app.bundle_id:
            raise ValueError("ConfirmRequest.action is for another app")
        require(self.turn_id, TurnId, "ConfirmRequest.turn_id")
        require(self.decision_id, str, "ConfirmRequest.decision_id")
        if not _DECISION_ID.fullmatch(self.decision_id):
            raise ValueError("ConfirmRequest.decision_id must be dec_ + 1-64 of A-Za-z0-9_-")
        require(self.rule_ids, tuple, "ConfirmRequest.rule_ids")
        if not all(type(r) is str and _RULE_ID.fullmatch(r) for r in self.rule_ids):
            raise ValueError("ConfirmRequest.rule_ids must be rule ids like confirm.send")
        if type(self.tier) is not Tier:
            raise TypeError("ConfirmRequest.tier must be a Tier")
        if self.tier is Tier.HEADS_UP and not heads_up_rules(self.rule_ids):
            raise ValueError("only heads-up rules may be shown as a heads-up")
        object.__setattr__(self, "text", free_text(self.action))
        object.__setattr__(self, "action_line", action_line(self.action))
        object.__setattr__(self, "why", why_for(self.rule_ids))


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


@dataclass(frozen=True, slots=True)
class HeadsUpApproved:
    """A heads-up went ahead: the user pressed Now, or the countdown ran out (F044)."""

    action_id: str
    decision_id: str
    by: Proceed

    @property
    def turn_outcome(self) -> TurnOutcome:
        return TurnOutcome.PROCEED

    def planner_feedback(self) -> str:
        return _PROCEEDED[self.by]


ConfirmResult = Approved | HeadsUpApproved | Cancelled


def judge(request: ConfirmRequest, answer: object) -> ConfirmResult:
    """Only the exact bytes `y\\n` or `Y\\n` approve; exactly `n\\n`/`N\\n` declines (F183, F138 security
    review (a): no stripping, so `y` without a newline, `y\\r\\n` or `Y \\n` is other input).
    F153 pop-up answers: only YES approves (with the request's own ids); NO/CANCEL decline; EXPIRED is the
    timeout; NOW (a heads-up button) on a must card is other input."""
    if type(answer) is PanelAnswer:
        if answer is PanelAnswer.YES:
            return Approved(request.action_id, request.decision_id)
        if answer in (PanelAnswer.NO, PanelAnswer.CANCEL):
            return Cancelled(CancelReason.DECLINED)
        if answer is PanelAnswer.EXPIRED:
            return Cancelled(CancelReason.TIMEOUT)
        return Cancelled(CancelReason.OTHER_INPUT)
    if type(answer) is NoAnswer:
        reason = CancelReason.OTHER if answer is NoAnswer.UNAVAILABLE else CancelReason.OTHER_INPUT
        return Cancelled(reason)
    if type(answer) is not bytes:
        return Cancelled(CancelReason.OTHER)
    if answer in (b"y\n", b"Y\n"):
        return Approved(request.action_id, request.decision_id)
    if answer in (b"n\n", b"N\n"):
        return Cancelled(CancelReason.DECLINED)
    return Cancelled(CancelReason.OTHER_INPUT)


def judge_heads_up(request: ConfirmRequest, answer: object) -> ConfirmResult:
    """Heads-up answers (F044): only a line that is exactly `y` or `Y` goes ahead now; anything else cancels.

    The answer is the raw bytes the terminal handed over: only exactly `y\n` / `Y\n` goes ahead, so bytes
    with no newline (a chunk handed over by Ctrl-D, or raw mode) cancel. Enter alone and `n`/`N` are the
    Cancel answer (declined); any other bytes, a line entered during the dwell, end of input or an over-long
    line is other input; no terminal is `other`.
    F153 pop-up answers: only NOW goes ahead now; NO/CANCEL decline; YES (a must button) and EXPIRED (a client
    expiry never stands in for the brain's countdown, F112 note) are other input.
    """
    if type(answer) is PanelAnswer:
        if answer is PanelAnswer.NOW:
            return HeadsUpApproved(request.action_id, request.decision_id, Proceed.NOW)
        if answer in (PanelAnswer.NO, PanelAnswer.CANCEL):
            return Cancelled(CancelReason.DECLINED)
        return Cancelled(CancelReason.OTHER_INPUT)
    if type(answer) is NoAnswer:
        reason = CancelReason.OTHER if answer is NoAnswer.UNAVAILABLE else CancelReason.OTHER_INPUT
        return Cancelled(reason)
    if type(answer) is not bytes:
        return Cancelled(CancelReason.OTHER)
    if answer in (b"y\n", b"Y\n"):
        return HeadsUpApproved(request.action_id, request.decision_id, Proceed.NOW)
    if answer in (b"\n", b"n\n", b"N\n"):
        return Cancelled(CancelReason.DECLINED)
    return Cancelled(CancelReason.OTHER_INPUT)
