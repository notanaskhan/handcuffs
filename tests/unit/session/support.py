"""Fakes for the F043 confirmation tests: a scripted Prompter, a fake async clock and a request builder."""

import asyncio
from collections.abc import Callable

from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.session.confirm import Answer, ConfirmRequest

HANG = object()  # a scripted answer that never comes (until the ask is cancelled)


def request(
    n: int = 1,
    *,
    agent: str = "Ada",
    agent_id: str = "agt_ada",
    turn: str = "trn_1",
    text: str = "hello",
    label: str = "Message body",
    app: str = "TextEdit",
) -> ConfirmRequest:
    return ConfirmRequest(
        agent=AgentRef(id=AgentId(agent_id), name=agent),
        app=AppRef(bundle_id="com.apple.TextEdit", pid=42, name=app),
        target_label=label,
        text=text,
        action_id=ActionId(f"act_{n}"),
        decision_id=f"dec_{n}",
        rule_ids=("confirm.send",),
        turn_id=TurnId(turn),
    )


class ScriptedPrompter:
    """Answers from a script: bytes (a raw line), a NoAnswer, a Future the test resolves, or HANG."""

    def __init__(self, answers: list[object]) -> None:
        self.answers = list(answers)
        self.shown: list[str] = []
        self.notices: list[str] = []
        self.cancelled = 0
        self.active = 0

    async def ask(self, show: Callable[[int], str]) -> Answer:
        self.shown.append(show(80))
        self.active += 1
        try:
            answer = self.answers.pop(0)
            if answer is HANG:
                await asyncio.get_running_loop().create_future()
            if isinstance(answer, asyncio.Future):
                answer = await answer
            assert isinstance(answer, Answer)
            return answer
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.active -= 1

    def notice(self, line: str) -> None:
        self.notices.append(line)


class FakeAsyncClock:
    """Sleeps finish only when advance() moves time past their deadline."""

    def __init__(self) -> None:
        self.now = 0.0
        self._sleepers: list[tuple[float, asyncio.Future[None]]] = []

    @property
    def sleepers(self) -> int:
        return len(self._sleepers)

    async def sleep(self, seconds: float) -> None:
        entry = (self.now + seconds, asyncio.get_running_loop().create_future())
        self._sleepers.append(entry)
        try:
            await entry[1]
        finally:
            self._sleepers.remove(entry)

    def advance(self, seconds: float) -> None:
        self.now += seconds
        for deadline, future in list(self._sleepers):
            if deadline <= self.now and not future.done():
                future.set_result(None)


async def settle(rounds: int = 20) -> None:
    for _ in range(rounds):
        await asyncio.sleep(0)


async def wait_until(check: Callable[[], bool], timeout_s: float = 2.0) -> None:
    """Poll a condition (real time, bounded) while pty I/O and the queue make progress."""
    async with asyncio.timeout(timeout_s):
        while not check():
            await asyncio.sleep(0.001)
