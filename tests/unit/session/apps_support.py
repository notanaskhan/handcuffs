"""F191 fakes for TaskApps tests: a peer hello, a recording wire, a sleep that moves a FakeClock (and can run
a hook at a given time), and `apps_result` messages. Offline; nothing real is listed."""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from hc.core.clock import FakeClock
from hc.core.refs import AppRef
from hc.session.sender import Sender
from hc.session.session import RUN_AGENT
from hc.session.task_apps import TaskApps
from hc.wire.codec import AppsResult, parse

NOTES = AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes")
CHROME = {"bundle_id": "com.google.Chrome", "name": "Google Chrome", "pids": [612], "installed": True}
SAFARI = {"bundle_id": "com.apple.Safari", "name": "Safari", "pids": [], "installed": True}
MS = 1_000_000


@dataclass(frozen=True)
class Peer:
    minor: int = 14
    types: frozenset[str] = frozenset({"hello", "observe", "observation", "apps", "apps_result"})


class FakeWire:
    def __init__(self, fail: BaseException | None = None) -> None:
        self.sent: list[Any] = []
        self.fail = fail

    async def send(self, message: Any) -> None:
        if self.fail is not None:
            raise self.fail
        self.sent.append(message)

    def ids(self) -> list[str]:
        return [m.id for m in self.sent]


@dataclass
class Sleeper:
    """`await sleep(s)` moves the clock by s and yields; `at(ms, fn)` runs fn once the clock reaches ms."""

    clock: FakeClock
    calls: int = 0
    hooks: list[tuple[int, Callable[[], None]]] = field(default_factory=list)

    def at(self, ms: int, fn: Callable[[], None]) -> None:
        self.hooks.append((self.clock.monotonic_ns() + ms * MS, fn))

    async def __call__(self, seconds: float) -> None:
        self.calls += 1
        self.clock.advance(int(seconds * 1e9))
        due = [h for h in self.hooks if h[0] <= self.clock.monotonic_ns()]
        self.hooks = [h for h in self.hooks if h not in due]
        for _, fn in due:
            fn()
        await asyncio.sleep(0)


class Spans:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def span(self, **fields: Any) -> None:
        self.rows.append(fields)


@dataclass
class Rig:
    apps: TaskApps
    wire: FakeWire
    clock: FakeClock
    sleep: Sleeper
    spans: Spans
    stop: list[bool]

    def elapsed_ms(self, since: int) -> float:
        return (self.clock.monotonic_ns() - since) / MS


def rig(*, private: bool = False, peer: Any = Peer(), fail: BaseException | None = None,
        target: AppRef = NOTES) -> Rig:  # fmt: skip
    clock = FakeClock()
    wire, sleep, spans, stop = FakeWire(fail), Sleeper(clock), Spans(), [False]
    sender = Sender(wire.send, private_app=target.bundle_id if private else None)
    apps = TaskApps(agent=RUN_AGENT, target=target, sender=sender, peer=peer, stopped=lambda: stop[0],
                    clock=clock, sleep=sleep, timing=spans)  # fmt: skip
    return Rig(apps, wire, clock, sleep, spans, stop)


def answer(reply_to: str, *entries: dict[str, Any], agent: str = "agt_cli", status: str = "listed",
           truncated: bool = False) -> AppsResult:  # fmt: skip
    refused = status == "refused"
    message = {"agent": agent, "id": "msg_0061appsresult", "ts_ns": 1, "type": "apps_result", "v": 1,
               "body": {"reply_to": reply_to, "status": status, "reason": "private_mode" if refused else None,
                        "truncated": truncated, "apps": [] if refused else list(entries)}}  # fmt: skip
    parsed = parse(json.dumps(message))
    assert isinstance(parsed, AppsResult)
    return parsed


def ids(rig_: Rig) -> list[str]:
    return rig_.wire.ids()


__all__ = ["CHROME", "MS", "NOTES", "RUN_AGENT", "SAFARI", "FakeWire", "Peer", "Rig", "Sleeper", "Spans",
           "answer", "ids", "rig"]  # fmt: skip
