"""F029 fakes: an in-process FakeClient behind a fake spawner, speaking the real wire to the real server.

The fake spawner gets exactly what the real one would (absolute path, env, token fd) and reads the token
from the inherited fd the way hc-client does, so tests can check the token travelled only through it.
Nothing here runs hc-client, touches AX, TCC, the screen or input.
"""

import asyncio
import contextlib
import copy
import errno
import json
import os
import secrets
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parents[2]
FIXTURES = ROOT / "protocol/fixtures/valid"
GOLDEN = ROOT / "tests/golden/observe_cli"
TAG = "0123456789ab"
HELLO_BODY: dict[str, Any] = {
    "capabilities": [], "client_version": "0.0.0", "minor": 21,
    "permissions": {"accessibility": "not_determined", "input_monitoring": "not_determined",
                    "microphone": "not_determined", "screen_recording": "not_determined"},
    "types": ["hello", "observe", "observation"],
}  # fmt: skip


def fixture(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return data


def golden(name: str) -> str:
    return (GOLDEN / f"{name}.txt").read_text(encoding="utf-8")


def drain_token(fd: int) -> tuple[bytes, bool]:
    """Everything on the fd without blocking, and whether EOF was reached (the write end was closed)."""
    os.set_blocking(fd, False)
    got = b""
    while True:
        try:
            chunk = os.read(fd, 128)
        except OSError as err:
            if err.errno == errno.EAGAIN:
                return got, False
            raise
        if not chunk:
            return got, True
        got += chunk


class Conn:
    """The fake client's connection. Like hc-client it sends a heartbeat every 0.5 s (F033) unless told not
    to, and `recv` skips the brain's own heartbeats."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer = reader, writer
        self.beats: asyncio.Task[None] | None = None
        self.brain_beats = 0

    async def send(self, message: dict[str, Any]) -> None:
        self.writer.write((json.dumps(message) + "\n").encode())
        await self.writer.drain()

    def start_heartbeats(self, tap: str | None = "absent") -> None:
        async def beat() -> None:
            seq = 0
            with contextlib.suppress(ConnectionError, OSError):
                while not self.writer.is_closing():
                    await self.send({"agent": "agt_session", "body": {"seq": seq, "tap": tap},
                                     "id": "msg_" + secrets.token_hex(8), "ts_ns": 1, "type": "heartbeat",
                                     "v": 1})  # fmt: skip
                    seq += 1
                    await asyncio.sleep(0.5)

        self.beats = asyncio.get_running_loop().create_task(beat())

    async def recv(self, timeout: float = 5.0) -> dict[str, Any]:
        while True:
            line = await asyncio.wait_for(self.reader.readline(), timeout)
            message: dict[str, Any] = json.loads(line)
            if message.get("type") != "heartbeat":
                return message
            self.brain_beats += 1

    def close(self) -> None:
        if self.beats is not None:
            self.beats.cancel()
        self.writer.close()


Behaviour = Callable[["FakeChild"], Awaitable[int | None]]


class FakeChild:
    """Stands in for the hc-client process. `returncode` is set when its behaviour returns or it is killed."""

    _next_pid = 70000

    heartbeats = True  # F033: a behaviour may turn them off (`no_heartbeats`)
    capabilities: tuple[str, ...] = ()  # F035: the hello's capabilities (hc-client sends "stop_tap" when ok)
    tap: str | None = "absent"  # F035: every heartbeat's `tap`
    types: tuple[str, ...] | None = None  # F036: the hello's `types` (None: HELLO_BODY's, without arm_result)
    leaves_on_eof = True  # batch A: like hc-client; a behaviour may turn it off to test the SIGTERM fallback

    def __init__(self, behaviour: Behaviour, path: Path, env: dict[str, str], token_fd: int) -> None:
        FakeChild._next_pid += 1
        self.pid = FakeChild._next_pid
        self.path, self.env, self.token_fd = path, dict(env), token_fd
        self.token_bytes, self.token_eof = drain_token(token_fd)
        self.token = self.token_bytes.decode().strip()
        self.returncode: int | None = None
        self.signals: list[str] = []
        self.requests: list[dict[str, Any]] = []
        self.conn: Conn | None = None
        self._task = asyncio.get_running_loop().create_task(self._run(behaviour))

    async def _run(self, behaviour: Behaviour) -> None:
        with contextlib.suppress(asyncio.CancelledError):
            code = await behaviour(self)
            if code is not None and self.returncode is None:
                self.returncode = code
                if self.conn is not None:
                    self.conn.close()

    async def connect(self) -> Conn:
        reader, writer = await asyncio.open_unix_connection(self.env["HC_SOCKET"])
        self.conn = Conn(reader, writer)
        body = dict(HELLO_BODY, token=self.token, capabilities=list(self.capabilities))
        if self.types is not None:
            body["types"] = list(self.types)
        await self.conn.send({"agent": "agt_session", "body": body, "id": "msg_" + secrets.token_hex(8),
                              "ts_ns": 1, "type": "hello", "v": 1})  # fmt: skip
        reply = await self.conn.recv()
        assert reply["type"] == "hello_ok", reply["type"]
        if self.heartbeats:
            self.conn.start_heartbeats(self.tap)
        return self.conn

    async def observe_request(self) -> dict[str, Any]:
        conn = self.conn or await self.connect()
        request = await conn.recv()
        self.requests.append(request)
        return request

    def poll(self) -> int | None:
        """Like hc-client (F033 `peerLost`), a connected child leaves with 0 once its connection has ended
        (the brain closes the session before it reaps)."""
        if (self.returncode is None and self.leaves_on_eof and self.conn is not None
                and getattr(self.conn.reader, "_eof", False)):  # fmt: skip
            self.returncode = 0
            self._task.cancel()
            self.conn.close()
        return self.returncode

    def _end(self, name: str, code: int) -> None:
        self.signals.append(name)
        if self.returncode is None:
            self.returncode = code
            self._task.cancel()
            if self.conn is not None:
                self.conn.close()

    def terminate(self) -> None:
        self._end("TERM", -15)

    def kill(self) -> None:
        self._end("KILL", -9)


class FakeSpawner:
    def __init__(self, behaviour: Behaviour) -> None:
        self.behaviour = behaviour
        self.children: list[FakeChild] = []

    def __call__(self, path: Path, env: dict[str, str], token_fd: int) -> FakeChild:
        child = FakeChild(self.behaviour, path, env, token_fd)
        self.children.append(child)
        return child

    @property
    def child(self) -> FakeChild:
        assert len(self.children) == 1
        return self.children[0]


def observation_for(request: dict[str, Any], name: str, agent: str | None = None,
                    **body: Any) -> dict[str, Any]:  # fmt: skip
    message = copy.deepcopy(fixture(name))
    message["agent"] = agent or request["agent"]
    message["body"].update(body)
    return message


async def forever() -> None:
    await asyncio.Event().wait()


def reply(name: str, agent: str | None = None, **body: Any) -> Behaviour:
    async def run(child: FakeChild) -> int | None:
        request = await child.observe_request()
        assert child.conn is not None
        await child.conn.send(observation_for(request, name, agent, **body))
        await forever()
        return None

    return run


def exit_with(code: int, after: str = "start") -> Behaviour:
    async def run(child: FakeChild) -> int | None:
        if after in ("hello", "observe"):
            await child.connect()
        if after == "observe":
            await child.observe_request()
        return code

    return run


def silent(connect: bool = True) -> Behaviour:
    async def run(child: FakeChild) -> int | None:
        if connect:
            await child.observe_request()
        await forever()
        return None

    return run


def no_heartbeats() -> Behaviour:
    """Connects, takes the observe request, then stays connected but never sends a heartbeat (F033)."""

    async def run(child: FakeChild) -> int | None:
        child.heartbeats = False
        await child.observe_request()
        await forever()
        return None

    return run


def disconnect_after_observe() -> Behaviour:
    async def run(child: FakeChild) -> int | None:
        await child.observe_request()
        assert child.conn is not None
        child.conn.close()
        await forever()
        return None

    return run


def after_observe(action: Callable[[], object]) -> Behaviour:
    async def run(child: FakeChild) -> int | None:
        await child.observe_request()
        action()
        await forever()
        return None

    return run


class FreshOnly:
    """F067: a fake planner that answers a task's first request with `script` and every re-plan (a request
    carrying one of the fixed re-plan notes: a declined card or a failed step re-plans now) with an empty
    turn, so a declined card ends its task instead of re-asking."""

    name = "fake"
    url_hash = None
    REPLAN = "Your previous plan stopped"

    def __init__(self, script: list[Any]) -> None:
        from hc.providers.fake import FakeProvider

        self.first, self.then = FakeProvider(script), FakeProvider([])
        self.replans = 0

    def stream(self, request: Any) -> Any:
        if self.REPLAN in request.prompt:
            self.replans += 1
            return self.then.stream(request)
        return self.first.stream(request)
