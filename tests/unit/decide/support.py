"""Shared fakes for the F046 decision-check tests (docs/sprints/F046.md rev 2.1)."""

import datetime
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hc.core.action import IntentClass, Verb
from hc.core.clock import FakeClock
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AppRef
from hc.decide.question import DecisionQuestion
from hc.observe.fence import new_tag
from hc.prompts.decision import DECISION_MAX_OUTPUT_TOKENS, build_decision_prompt
from hc.providers.base import ProviderRequest
from hc.telemetry.timing import TimingLog

AGENT = AgentId("agt_d")
TURN = TurnId("trn_d")
APP = AppRef(bundle_id="com.apple.TextEdit", pid=3, name="TextEdit")
SECRET = "Quarterly salary sheet"  # question text that must never reach a span


def question(**kw: Any) -> DecisionQuestion:
    base: dict[str, Any] = {
        "action_id": ActionId.new(),
        "agent": AGENT,
        "turn": TURN,
        "app": APP,
        "verb": Verb.TAP,
        "intent": IntentClass.NAVIGATE,
        "summary": f'tap e1 "{SECRET}"',
        "target": SECRET,
    }
    return DecisionQuestion(**{**base, **kw})


class Spans:
    """A SpanRecorder that keeps what it was given (in memory, no I/O)."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def span(self, **kw: Any) -> None:
        self.calls.append(kw)

    def named(self, name: str) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["span"] == name]


class BrokenSpans:
    def span(self, **kw: Any) -> None:
        raise OSError("disk full")


def factory(
    tag: str | None = None, seen: list[ProviderRequest] | None = None
) -> Callable[..., ProviderRequest]:
    """What session code will build: the decision prompt (prompts/decision.py) inside a ProviderRequest."""
    session_tag = tag or new_tag()

    def make(q: DecisionQuestion) -> ProviderRequest:
        prompt = build_decision_prompt(
            template=q.template, app=q.app, verb=q.verb, intent=q.intent, summary=q.summary, target=q.target,
            tag=session_tag,
        )  # fmt: skip
        request = ProviderRequest(
            agent=q.agent, turn=q.turn or TURN, app=q.app, model="fake-decider", system=prompt.system,
            prompt=prompt.user, max_output_tokens=DECISION_MAX_OUTPUT_TOKENS,
        )  # fmt: skip
        if seen is not None:
            seen.append(request)
        return request

    return make


def timing_log(tmp: Path) -> tuple[TimingLog, FakeClock, Path]:
    clock = FakeClock(date=datetime.date(2026, 12, 17))
    return TimingLog(tmp / "logs", clock), clock, tmp / "logs" / "timing-20261217.jsonl"
