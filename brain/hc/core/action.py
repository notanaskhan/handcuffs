"""Action: one thing an agent wants to do in one app. It can't exist without an agent and a target app."""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import ClassVar

from hc.core.ids import ActionId, TurnId
from hc.core.refs import AgentRef, AppRef, require


class Verb(StrEnum):
    """Command language verbs (plan.md section 4.2), plus one runtime-only verb: `bring_forward` (F053,
    ADR 0037), a focus change the gate judges. The parser and `to_action` never produce it; only
    hc.session.session_focus builds one. `file` (file-tools, ADR 0079) is runtime-only too: only the vision
    path's `files` tool builds one (hc.cu.files_step)."""

    TAP = "tap"
    PUT = "put"
    KEYS = "keys"
    SCROLL = "scroll"
    PICK = "pick"
    FIND = "find"
    LAUNCH = "launch"
    WAIT = "wait"
    LOOK = "look"
    ASK = "ask"
    SAY = "say"
    DONE = "done"
    FAIL = "fail"
    BRING_FORWARD = "bring_forward"  # runtime-only (F053): never parsed from a planner line
    FILE = "file"  # runtime-only (file-tools, ADR 0079): the `files` tool's operations; never parsed
    INTEGRATION = "integration"  # runtime-only (ADR 0085): calendar / reminders / contacts; never parsed


# interact (human 2026-12-22): verbs that only read, wait or talk. They never post input, so nothing on the
# way to the gate refuses them for a stale view or a moved focus (a look IS the re-observe).
READ_ONLY_VERBS = frozenset({Verb.LOOK, Verb.FIND, Verb.WAIT, Verb.SAY, Verb.DONE, Verb.FAIL, Verb.ASK})


class IntentClass(StrEnum):
    """What the gate reasons about (plan.md section 4.2). Assigned by F012, never by the model."""

    READ = "read"
    NAVIGATE = "navigate"
    TYPE = "type"
    SEND = "send"
    DELETE = "delete"
    QUIT = "quit"
    SPEND = "spend"
    CREDENTIAL = "credential"
    LAUNCH = "launch"
    FOCUS_CHANGE = "focus_change"  # F053: bringing an app forward (the runtime's bring_forward verb)
    CLOSE = "close"  # F195: closing a tab or window (just runs; quitting an app is QUIT)


@dataclass(frozen=True, slots=True, kw_only=True)
class Action:
    id: ActionId
    agent: AgentRef
    app: AppRef
    verb: Verb
    args: Mapping[str, str | int] = field(default_factory=lambda: MappingProxyType({}))
    target: str | None = None
    intent: IntentClass | None = None
    turn: TurnId | None = None
    line_no: int | None = None

    __hash__: ClassVar[None] = None  # type: ignore[assignment]  # args mapping is not hashable

    def __post_init__(self) -> None:
        require(self.id, ActionId, "Action.id")
        require(self.agent, AgentRef, "Action.agent")
        require(self.app, AppRef, "Action.app")
        require(self.verb, Verb, "Action.verb")
        require(self.args, Mapping, "Action.args")
        for key, value in self.args.items():
            require(key, str, "Action.args key")
            require(value, (str, int), f"Action.args[{key!r}]")
        object.__setattr__(self, "args", MappingProxyType(dict(self.args)))
        if self.target is not None:
            require(self.target, str, "Action.target")
            if not re.fullmatch(r"e[0-9]{1,6}", self.target):
                raise ValueError(f"Action.target must be an element ref like e12, got {self.target!r}")
        if self.intent is not None:
            require(self.intent, IntentClass, "Action.intent")
        if self.turn is not None:
            require(self.turn, TurnId, "Action.turn")
        if self.line_no is not None:
            require(self.line_no, int, "Action.line_no")
            if self.line_no < 1:
                raise ValueError("Action.line_no starts at 1")
