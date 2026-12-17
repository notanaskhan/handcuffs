"""Fakes for the F092 decision-check tests: a fake timer, a call-counting FakeProvider, questions, checks.

Offline and deterministic: the 400 ms timeout runs on FakeTimer (no real time passes); the model path is the
real ModelDecider over the real stream_turn, fed by FakeProvider.
"""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from typing import Any

from hc.core.action import Action, IntentClass, Verb
from hc.core.clock import FakeClock
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.decide.addressed import AddressedQuestion, addressed_question
from hc.decide.checks import DecisionChecks
from hc.decide.from_action import (
    Readback,
    ScreenChange,
    StaleQuestion,
    StepQuestion,
    TargetText,
    Verify,
    stale_question,
    step_question,
)
from hc.providers.base import Chunk, ProviderRequest
from hc.providers.fake import FakeProvider, Stall, Step, Text
from hc.safety.gate import STAGE_TIMEOUT_S
from hc.session.decisions_wiring import DecisionRoute, build_checks
from unit.decide.support import Spans

AGENT = AgentRef(id=AgentId("agt_nova"), name="Nova")
APP = AppRef(bundle_id="com.apple.TextEdit", pid=3, name="TextEdit")
TURN = TurnId("trn_c")
TAG = "0123456789ab"


class FakeTimer:
    """A fake clock with a fake async sleep: time moves only on advance(), in whole nanoseconds."""

    def __init__(self) -> None:
        self.clock = FakeClock(start_ns=0)
        self._sleepers: list[tuple[int, asyncio.Future[None]]] = []

    @property
    def sleepers(self) -> int:
        return len(self._sleepers)

    async def sleep(self, seconds: float) -> None:
        entry = (self.clock.monotonic_ns() + round(seconds * 1e9), asyncio.get_running_loop().create_future())
        self._sleepers.append(entry)
        try:
            await entry[1]
        finally:
            self._sleepers.remove(entry)

    def advance(self, seconds: float) -> None:
        self.clock.advance(round(seconds * 1e9))
        for deadline, future in list(self._sleepers):
            if deadline <= self.clock.monotonic_ns() and not future.done():
                future.set_result(None)


class CountingProvider(FakeProvider):
    """FakeProvider that counts stream() calls and keeps every request (for canary scans)."""

    def __init__(self, script: Sequence[Step], **kw: Any) -> None:
        super().__init__(script, **kw)
        self.calls = 0
        self.requests: list[ProviderRequest] = []

    def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        self.calls += 1
        self.requests.append(request)
        return super().stream(request)


def answering(text: str) -> CountingProvider:
    return CountingProvider([Text(text)])


def stalling() -> CountingProvider:
    return CountingProvider([Stall()])


def checks(provider: Any = None, timer: FakeTimer | None = None, spans: Any = None,
           tag: str = TAG, on_call: Any = None) -> DecisionChecks:  # fmt: skip
    """The session's DecisionChecks, as session/decisions_wiring.py builds it, on the fake timer."""
    timer = timer or FakeTimer()
    route = None if provider is None else DecisionRoute(provider, "fake-decider")
    built = build_checks(route, tag=tag, clock=timer.clock, timing=spans if spans is not None else Spans(),
                         on_call=on_call)  # fmt: skip
    return DecisionChecks(decider=built.decider, clock=timer.clock, timing=built.timing,
                          gate_limit_s=STAGE_TIMEOUT_S, sleep=timer.sleep)  # fmt: skip


def act(verb: Verb = Verb.PUT, target: str | None = "e1", **args: str | int) -> Action:
    if verb is Verb.PUT and not args:
        args = {"text": "hello"}
    return Action(id=ActionId.new(), agent=AGENT, app=APP, verb=verb, target=target, args=args, turn=TURN,
                  line_no=1)  # fmt: skip


def addressed_q(utterance: str = "open the file", *, ptt: bool = False,
                others: tuple[str, ...] = ("Orion",)) -> AddressedQuestion:  # fmt: skip
    return addressed_question(agent=AGENT, app=APP, turn=None, other_names=others, utterance=utterance,
                              push_to_talk=ptt)  # fmt: skip


def step_q(verify: Verify = Verify.UNVERIFIABLE, *, after: str | None = "other", secure: bool = False,
           action: Action | None = None) -> StepQuestion:  # fmt: skip
    return step_question(action or act(), intent=IntentClass.TYPE, target=TargetText("Title", secure=secure),
                         verify=verify, before=Readback(value=""), after=Readback(value=after))  # fmt: skip


def stale_q(change: ScreenChange | None = None, n: int = 1) -> StaleQuestion:
    rows = [(act(Verb.TAP, f"e{i + 1}"), IntentClass.NAVIGATE, TargetText("Open"), TargetText("Open"))
            for i in range(n)]  # fmt: skip
    return stale_question(rows, change=change or ScreenChange(rows_changed=2))


UNSURE_QUESTIONS = {
    "addressed": addressed_q,
    "step_done": step_q,
    "plan_stale": stale_q,
}
DEFAULT_ANSWERS = {"addressed": "unsure", "step_done": "unsure", "plan_stale": "stale"}
VALID_DEFINITE = {
    "addressed": ("yes", "no"),
    "step_done": ("done", "not_done"),
    "plan_stale": ("fresh", "stale"),
}


async def settle(rounds: int = 30) -> None:
    for _ in range(rounds):
        await asyncio.sleep(0)
