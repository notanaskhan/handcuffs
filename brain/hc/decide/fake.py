"""FakeDecider: scripted answers, delays, hangs and exceptions for tests (no model, no network).

Each decide() call plays the next script step. A plain value is returned as-is (so tests can feed
`"maybe"`, JSON or None to check_decision); `Reply` waits on the injected sleep first; `Hang` never
returns until cancelled; `Raise` raises. Past the end of the script, decide() raises RuntimeError.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from hc.decide.question import DecisionQuestion
from hc.decide.verdict import DecisionAnswer


@dataclass(frozen=True, slots=True)
class Reply:
    value: object
    delay_s: float = 0.0


@dataclass(frozen=True, slots=True)
class Hang:
    pass


@dataclass(frozen=True, slots=True)
class Raise:
    error: BaseException


class FakeDecider:
    def __init__(
        self, script: Sequence[object], *, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    ) -> None:
        self.script = tuple(script)
        self.calls = 0
        self.questions: list[DecisionQuestion] = []
        self._sleep = sleep

    async def decide(self, question: DecisionQuestion) -> DecisionAnswer:
        self.questions.append(question)
        if self.calls >= len(self.script):
            raise RuntimeError("FakeDecider script exhausted")
        step = self.script[self.calls]
        self.calls += 1
        if isinstance(step, Hang):
            await asyncio.Event().wait()
        if isinstance(step, Raise):
            raise step.error
        if isinstance(step, Reply):
            if step.delay_s:
                await self._sleep(step.delay_s)
            step = step.value
        return step  # type: ignore[return-value]  # scripted on purpose: may be anything
