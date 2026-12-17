"""F033: the brain's side of liveness. It sends heartbeats every 0.5 s and closes a client that sent none
for 1 s (`heartbeat_missed`), tolerating its own stalls. Real AF_UNIX sockets in a temp dir, a FakeClock and
a fake sleep the test moves by hand.

Test step 4 ("client socket closes -> all agents stop") is F034's `peer_lost` trigger, proven by F034's own
test. Here the heartbeat-silence close is shown to emit the same `disconnected` event and, through the CLI's
real `Link`, to reach F034's StopSwitch as `peer_lost`, halting every registered session (contract Rev 3
item 5).
"""

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from hc.cli.link import Link, LinkConfig
from hc.core.clock import FakeClock
from hc.server.liveness import heartbeat
from hc.server.server import SessionEvent, WrongDirection
from hc.session.stop import StopSwitch
from hc.wire.codec import dump, parse
from unit.server.support import heartbeat_line, running, stop_line, until
from unit.server.test_hello import line

NS = 1_000_000_000


class FakeSleep:
    """`sleep(seconds)` waits until the FakeClock passes now + seconds; `advance` moves it and wakes them."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.waiting: list[tuple[int, asyncio.Future[None]]] = []

    async def __call__(self, seconds: float) -> None:
        deadline = self.clock.monotonic_ns() + max(0, int(seconds * NS))
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self.waiting.append((deadline, future))
        await future

    def wake(self) -> None:
        now = self.clock.monotonic_ns()
        due = [(d, f) for d, f in self.waiting if d <= now]
        self.waiting = [(d, f) for d, f in self.waiting if d > now]
        for _, future in due:
            if not future.done():
                future.set_result(None)

    async def advance(self, seconds: float, step: float = 0.1) -> None:
        """Moves time in steps, letting the loop run between them."""
        left = seconds
        while left > 1e-9:
            move = min(step, left)
            self.clock.advance(round(move * NS))
            left -= move
            self.wake()
            for _ in range(5):
                await asyncio.sleep(0)
        await asyncio.sleep(0.01)


def live_kw(clock: FakeClock, sleep: FakeSleep, **extra: Any) -> dict[str, Any]:
    return {"clock": clock, "sleep": sleep, "heartbeat_interval_s": 0.5, "peer_timeout_s": 1.0, **extra}


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def lost(events: list[SessionEvent]) -> list[str | None]:
    return [e.reason for e in events if e.kind == "disconnected"]


def test_production_defaults_are_half_a_second_and_one_second() -> None:
    from hc.server import liveness

    assert liveness.HEARTBEAT_INTERVAL_S == 0.5 and liveness.PEER_TIMEOUT_S == 1.0


def test_brain_heartbeats_every_half_second_after_hello_only(short_tmp: Path) -> None:
    async def main() -> None:
        clock = FakeClock()
        sleep = FakeSleep(clock)
        async with running(short_tmp / "run", **live_kw(clock, sleep)) as h:
            reader, writer, _ = await h.authed()
            seqs = []
            for _ in range(3):
                writer.write(heartbeat_line())  # keep our side alive
                await writer.drain()
                await sleep.advance(0.5)
                message = json.loads(await asyncio.wait_for(reader.readline(), 2))
                assert message["type"] == "heartbeat" and message["agent"] == "agt_session"
                assert message["body"]["tap"] is None
                parse(json.dumps(message))  # valid against the wire model
                seqs.append(message["body"]["seq"])
            assert seqs == [0, 1, 2]
            writer.close()
            await until(lambda: len(lost(h.events)) == 1)
            await sleep.advance(2.0)
            assert not sleep.waiting  # the sender and the watchdog are gone with the session

    run(main())


def test_client_heartbeats_keep_the_session(short_tmp: Path) -> None:
    async def main() -> None:
        clock = FakeClock()
        sleep = FakeSleep(clock)
        async with running(short_tmp / "run", **live_kw(clock, sleep)) as h:
            _, writer, _ = await h.authed()
            for _ in range(10):
                writer.write(heartbeat_line())
                await writer.drain()
                await sleep.advance(0.5)
            assert lost(h.events) == []
            writer.close()

    run(main())


def test_silence_of_one_second_ends_the_session_and_point_nine_does_not(short_tmp: Path) -> None:
    async def main() -> None:
        clock = FakeClock()
        sleep = FakeSleep(clock)
        async with running(short_tmp / "run", **live_kw(clock, sleep)) as h:
            reader, writer, _ = await h.authed()
            await sleep.advance(0.9)
            assert lost(h.events) == []
            await sleep.advance(0.1)
            await until(lambda: lost(h.events) == ["heartbeat_missed"])
            assert await asyncio.wait_for(reader.read(), 2) is not None  # the socket was closed
            writer.close()

    run(main())


def test_a_slow_handler_is_not_the_peers_silence(short_tmp: Path) -> None:
    async def main() -> None:
        clock = FakeClock()
        sleep = FakeSleep(clock)
        seen: list[str] = []

        async def slow(message: Any) -> None:
            seen.append(message.type)
            if message.type == "stop":
                await sleep(0.8)

        async with running(short_tmp / "run", handler=slow, **live_kw(clock, sleep)) as h:
            _, writer, _ = await h.authed()
            writer.write(stop_line() + heartbeat_line())  # the beat waits behind the slow handler
            await writer.drain()
            await sleep.advance(0.8)
            await until(lambda: "heartbeat" in seen)
            await sleep.advance(0.7)
            assert lost(h.events) == []
            writer.close()

    run(main())


def test_a_stalled_brain_loop_takes_queued_beats_before_declaring_loss(short_tmp: Path) -> None:
    async def main() -> None:
        clock = FakeClock()
        sleep = FakeSleep(clock)
        async with running(short_tmp / "run", **live_kw(clock, sleep)) as h:
            _, writer, _ = await h.authed()
            fd = writer.get_extra_info("socket").fileno()
            # Synchronously, with no await: beats reach the kernel buffer, then 1.5 s pass in one jump.
            os.write(fd, heartbeat_line() + heartbeat_line())
            clock.advance(int(1.5 * NS))
            sleep.wake()
            await asyncio.sleep(0.05)
            assert lost(h.events) == []
            # Truly silent from here on: the session ends.
            await sleep.advance(1.6)
            await until(lambda: lost(h.events) == ["heartbeat_missed"])
            writer.close()

    run(main())


def test_send_allows_heartbeat_and_still_refuses_every_other_client_type(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            reader, writer, _ = await h.authed()
            await h.server.send(heartbeat(0, 1))
            assert json.loads(await asyncio.wait_for(reader.readline(), 2))["type"] == "heartbeat"
            for name in ("observation", "act_result", "bring_forward_done", "arm", "disarm", "stop",
                         "focus_changed", "user_activity", "confirm_reply", "transcript"):  # fmt: skip
                message = _fixture(name)
                try:
                    await h.server.send(message)
                except WrongDirection:
                    continue
                raise AssertionError(f"{name} was sent")
            writer.close()

    run(main())


def _fixture(name: str) -> Any:
    root = Path(__file__).parents[3] / "protocol/fixtures/valid"
    path = next(p for p in sorted(root.glob(f"{name}*.json")) if p.stem.split("--")[0] == name)
    return parse(path.read_text(encoding="utf-8"))


def test_brain_heartbeat_message_shape() -> None:
    message = heartbeat(7, 123)
    data = json.loads(dump(message))
    assert data["agent"] == "agt_session" and data["body"] == {"seq": 7, "tap": None}
    assert data["id"].startswith("msg_") and data["ts_ns"] == 123


class _Halted:
    """A registered session stand-in: records its halt."""

    def __init__(self, name: str) -> None:
        self.agent = type("Agent", (), {"id": f"agt_{name}"})()
        self.target = type("Target", (), {"bundle_id": "com.example.Sample"})()
        self.halts = 0

    def halt(self) -> None:
        self.halts += 1


def test_heartbeat_silence_reaches_the_stop_switch_as_peer_lost(short_tmp: Path) -> None:
    """Test step 4: the real server's watchdog closes a silent client; the CLI's real Link turns that
    `disconnected("heartbeat_missed")` into F034's `switch.stop("peer_lost")`, halting every session."""

    async def main() -> None:
        clock = FakeClock()
        sleep = FakeSleep(clock)
        switch = StopSwitch()
        sessions = [_Halted("one"), _Halted("two")]
        for session in sessions:
            switch.register(session)

        async def ignore(message: Any) -> None:
            return None

        link = Link(LinkConfig(run_dir=short_tmp / "run", clock=clock), "com.example.Sample", ignore, switch)
        link.server._sleep = sleep  # the injected fake sleep (the server's own clock is `clock`)
        link._body_running = True  # as inside Link.main, while the run's body is going
        await link.server.start()
        try:
            assert link.server.path is not None
            reader, writer = await asyncio.open_unix_connection(str(link.server.path))
            writer.write(line(token=link.token))
            await writer.drain()
            assert json.loads(await asyncio.wait_for(reader.readline(), 2))["type"] == "hello_ok"
            assert not switch.stopped
            await sleep.advance(1.0)  # the client sends no heartbeat
            await until(lambda: link.lost.is_set())
            assert switch.stopped and switch.source == "peer_lost"
            assert [s.halts for s in sessions] == [1, 1]
            writer.close()
        finally:
            await link.server.close()

    run(main())
