"""A real BrainServer on a short temp path plus a tiny NDJSON client, for the F020 tests."""

import asyncio
import contextlib
import json
import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from hc.core.clock import FakeClock
from hc.server.server import BrainServer, SessionEvent
from hc.wire.codec import Message
from unit.server.test_hello import HELLO, TOKEN, line

KEY = "9f" * 32
ISSUED: list[str] = []  # every ticket key handed out, so a log check can look for all of them


def stop_line() -> bytes:
    msg = {"agent": "agt_session", "body": {"source": "button"}, "id": "msg_" + secrets.token_hex(8),
           "ts_ns": 2, "type": "stop", "v": 1}  # fmt: skip
    return (json.dumps(msg) + "\n").encode()


def heartbeat_line(seq: int = 1) -> bytes:
    msg = {"agent": "agt_session", "body": {"seq": seq, "tap": "ok"}, "id": "msg_" + secrets.token_hex(8),
           "ts_ns": 3, "type": "heartbeat", "v": 1}  # fmt: skip
    return (json.dumps(msg) + "\n").encode()


class Harness:
    def __init__(self, run_dir: Path, **kw: Any) -> None:
        self.got: list[Message] = []
        self.events: list[SessionEvent] = []
        self.keys_issued: list[str] = []
        self.clients: list[asyncio.StreamWriter] = []
        handler = kw.pop("handler", None) or self.record
        provider = kw.pop("provider", None) or self.new_key
        self.clock = kw.pop("clock", None) or FakeClock()
        # F033: the F020 tests don't exchange heartbeats; the liveness tests pass the real 0.5 s / 1 s.
        kw.setdefault("heartbeat_interval_s", 3600.0)
        kw.setdefault("peer_timeout_s", 3600.0)
        self.server = BrainServer(run_dir, TOKEN, provider, handler=handler, clock=self.clock,
                                  on_session=self.events.append, **kw)  # fmt: skip

    async def record(self, message: Message) -> None:
        self.got.append(message)

    def new_key(self) -> str:
        key = secrets.token_hex(32)
        self.keys_issued.append(key)
        ISSUED.append(key)
        return key

    async def connect(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        assert self.server.path is not None
        reader, writer = await asyncio.open_unix_connection(str(self.server.path))
        self.clients.append(writer)
        return reader, writer

    async def authed(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, dict[str, Any]]:
        reader, writer = await self.connect()
        writer.write(line())
        await writer.drain()
        reply = json.loads(await asyncio.wait_for(reader.readline(), 2))
        assert reply["type"] == "hello_ok", reply
        return reader, writer, reply


@asynccontextmanager
async def running(run_dir: Path, **kw: Any) -> AsyncIterator[Harness]:
    h = Harness(run_dir, **kw)
    await h.server.start()
    try:
        yield h
    finally:
        await h.server.close()
        for writer in h.clients:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()


async def until(predicate: Callable[[], bool], timeout: float = 2.0) -> None:
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.005)


async def closed(reader: asyncio.StreamReader, timeout: float = 2.0) -> bytes:
    """Everything the server sends until it closes the connection."""
    async with asyncio.timeout(timeout):
        return await reader.read()


__all__ = [
    "HELLO",
    "ISSUED",
    "KEY",
    "TOKEN",
    "Harness",
    "closed",
    "heartbeat_line",
    "line",
    "running",
    "stop_line",
    "until",
]
