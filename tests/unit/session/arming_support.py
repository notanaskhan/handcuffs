"""Shared fakes for the F136 ArmExchange tests (test_arming.py, test_arming_stop.py)."""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hc.core.clock import FakeClock
from hc.session.arming import (
    ArmExchange,
    ArmOutcome,
)
from hc.wire.codec import Arm, ArmResult, Disarm, Message, parse
from unit.session.support import FakeAsyncClock, settle

VALID = Path(__file__).parents[3] / "protocol/fixtures/valid"


@dataclass
class Peer:
    minor: int = 1
    types: frozenset[str] = frozenset({"arm_result", "hello"})


class Stopped:
    def __init__(self) -> None:
        self.value = False

    def __call__(self) -> bool:
        return self.value


@dataclass
class FakeClient:
    """Records what the brain sends. `mode`: ok (returns at once), hang (never returns), raise."""

    mode: str = "ok"
    sent: list[Message] = field(default_factory=list)
    on_arm: Callable[[Arm], None] | None = None

    async def send(self, message: Message) -> None:
        self.sent.append(message)
        if isinstance(message, Arm) and self.on_arm is not None:
            self.on_arm(message)
        if self.mode == "hang":
            await asyncio.Event().wait()
        if self.mode == "raise":
            raise ConnectionResetError("gone")

    def arms(self) -> list[Arm]:
        return [m for m in self.sent if isinstance(m, Arm)]

    def disarms(self) -> list[str]:
        return [m.body.reason for m in self.sent if isinstance(m, Disarm)]


def result(
    arm_id: str, status: str = "armed", reason: str | None = None, agent: str = "agt_session"
) -> ArmResult:
    data: dict[str, Any] = json.loads((VALID / "arm_result--armed.json").read_text())
    data["body"] = {"reply_to": arm_id, "status": status, "reason": reason}
    data["agent"] = agent
    message = parse(json.dumps(data))
    assert isinstance(message, ArmResult)
    return message


def exchange(stopped: Stopped | None = None) -> tuple[ArmExchange, FakeAsyncClock, Stopped]:
    sleeper, flag = FakeAsyncClock(), stopped or Stopped()
    return ArmExchange(clock=FakeClock(), sleep=sleeper.sleep, stopped=flag), sleeper, flag


async def started(ex: ArmExchange, client: FakeClient, peer: Peer | None = None) -> asyncio.Task[ArmOutcome]:
    task = asyncio.ensure_future(ex.request(client.send, peer or Peer()))
    await settle()
    return task
