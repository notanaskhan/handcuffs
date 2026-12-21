"""Fakes for the F043/F044 confirmation tests: a scripted Prompter, a fake async clock, request builders."""

import asyncio
from collections.abc import Awaitable, Callable

from hc.core.action import Action, Verb
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.risk import REVERSIBLE
from hc.safety.tiers import Tier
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
    rule_ids: tuple[str, ...] = ("confirm.send",),
    tier: Tier = Tier.MUST,
) -> ConfirmRequest:
    who = AgentRef(id=AgentId(agent_id), name=agent)
    where = AppRef(bundle_id="com.apple.TextEdit", pid=42, name=app)
    action = Action(id=ActionId(f"act_{n}"), agent=who, app=where, verb=Verb.PUT, target="e7",
                    args={"text": text, "at": "end"})  # F138: the card's text is the action's  # fmt: skip
    return ConfirmRequest(
        agent=who,
        app=where,
        target_label=label,
        action=action,
        action_id=ActionId(f"act_{n}"),
        decision_id=f"dec_{n}",
        rule_ids=rule_ids,
        turn_id=TurnId(turn),
        tier=tier,
    )


def heads_up(n: int = 1, **kw: str) -> ConfirmRequest:
    """A heads-up request (F044): the reversible-change rule, the only one allowed to use the tier."""
    return request(n, rule_ids=(REVERSIBLE,), tier=Tier.HEADS_UP, **kw)  # type: ignore[arg-type]


class ScriptedPrompter:
    """Answers from a script: bytes (a raw line), a NoAnswer, a Future the test resolves, or HANG.

    Heads-up (`countdown`): the same answers, after calling `shown()` at once; or a Script, an async
    function given `shown` that runs the whole prompt (to call it late, twice, never, or answer first).
    """

    def __init__(self, answers: list[object], *, visible: Callable[[], bool] = lambda: True) -> None:
        self.answers = list(answers)
        self.shown: list[str] = []
        self.notices: list[str] = []
        self.cancelled = 0
        self.active = 0
        self.shown_callbacks: list[Callable[[], None]] = []
        self._visible = visible

    async def countdown(
        self, show: Callable[[int], str], shown: Callable[[], None], request: object = None
    ) -> Answer:
        self.shown.append(show(80))
        self.shown_callbacks.append(shown)
        self.active += 1
        try:
            answer = self.answers.pop(0)
            if isinstance(answer, Script):
                answer = await answer.run(shown)
            else:
                shown()
                answer = await _scripted(answer)
            assert isinstance(answer, Answer)
            return answer
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.active -= 1

    def visible(self) -> bool:
        return self._visible()

    async def ask(self, show: Callable[[int], str], request: object = None) -> Answer:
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

    def monotonic(self) -> float:
        return self.now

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


async def _scripted(answer: object) -> object:
    if answer is HANG:
        await asyncio.get_running_loop().create_future()
    if isinstance(answer, asyncio.Future):
        return await answer
    return answer


class Script:
    """A heads-up prompt run by the test: `run(shown)` decides when (or whether) `shown()` is called."""

    def __init__(self, run: Callable[[Callable[[], None]], Awaitable[object]]) -> None:
        self.run = run
