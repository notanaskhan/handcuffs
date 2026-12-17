"""F101 test helper: plays the menu-bar app's side of an `hc session` tree (the app channel socketpair and the
stop-line pipe) and builds the in-process SessionConfig around the e2e FakeSpawner."""

import asyncio
import contextlib
import io
import json
import os
import socket
from pathlib import Path
from typing import Any

from e2e.support import FakeChild, FakeSpawner, observation_for
from hc.cli.session_cmd import SessionConfig
from hc.core.clock import FakeClock
from hc.session.run_once import RunSettings

HOSTS = frozenset({"dev.handcuffs.app"})


def task_id(n: int) -> str:
    """A valid v1.1 task id (tsk_ + 16 alphanumerics), distinct per n."""
    return f"tsk_{n:016d}"


class AppSide:
    def __init__(self) -> None:
        self.brain, self.app = socket.socketpair()
        self.app.setblocking(False)
        self.stop_read, self.stop_write = os.pipe()
        self.buffer = b""
        self.exits: list[int] = []
        self.started = False  # set once run_session started its reader thread
        self.tasks = 0

    def send(self, kind: str, **body: Any) -> None:
        if kind == "task":  # app channel v1.1 (F180): every task carries an app-minted id
            self.tasks += 1
            body.setdefault("id", task_id(self.tasks))
        line = json.dumps({"v": 1, "type": kind, "body": body}, separators=(",", ":")) + "\n"
        self.app.sendall(line.encode())

    def send_raw(self, data: bytes) -> None:
        self.app.sendall(data)

    def stop_byte(self) -> None:
        os.write(self.stop_write, b"s")

    async def recv(self, timeout: float = 10.0) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while b"\n" not in self.buffer:
            assert loop.time() < deadline, "no app-channel message in time"
            try:
                data = self.app.recv(65536)
            except BlockingIOError:
                await asyncio.sleep(0.005)
                continue
            if not data:
                raise EOFError
            self.buffer += data
        line, self.buffer = self.buffer.split(b"\n", 1)
        message: dict[str, Any] = json.loads(line)
        return message

    async def until(self, kind: str, timeout: float = 10.0, **match: Any) -> dict[str, Any]:
        while True:
            message = await self.recv(timeout)
            if message["type"] == kind and all(message["body"].get(k) == v for k, v in match.items()):
                return message

    def close_app(self) -> None:
        with contextlib.suppress(OSError):
            self.app.close()
        with contextlib.suppress(OSError):
            os.close(self.stop_write)

    async def close(self, cfg: SessionConfig | None = None) -> None:
        """App end first; then wait for the brain's reader thread to see EOF (its lifeline 'exit' is recorded,
        never real) before the brain end is closed, so no thread is left in select() on a reused fd. The
        stop read end is closed here only if the link didn't already close it (never a reused fd)."""
        self.close_app()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 10
        while self.started and not self.exits and loop.time() < deadline:
            await asyncio.sleep(0.01)
        with contextlib.suppress(OSError):
            self.brain.close()
        if cfg is None or cfg.app_stop_fd == self.stop_read:
            with contextlib.suppress(OSError):
                os.close(self.stop_read)

    def config(self, short_tmp: Path, tmp_path: Path, client: Path, spawner: Any, provider: Any = None,
               **extra: Any) -> SessionConfig:  # fmt: skip
        self.started = True  # run_session always starts the reader thread
        settings = RunSettings(provider=provider, model="fake-model", reply_grace_s=1.0)
        base_env = extra.pop("base_env", {"HOME": "/Users/nobody"})
        return SessionConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client,
                             spawn=spawner, clock=FakeClock(), base_env=base_env,
                             stdout=io.StringIO(), stderr=io.StringIO(), hello_timeout_s=5.0,
                             host=lambda: HOSTS, language=lambda: "en", settings=settings,
                             app_fd=self.brain.fileno(), app_stop_fd=self.stop_read,
                             exit_now=self.exits.append, lifeline_grace_s=0.0, **extra)  # fmt: skip


async def answering(child: FakeChild) -> int | None:
    """Connects, answers every observe with the Notes-like fixture, records everything else."""
    conn = await child.connect()
    while True:
        message = await conn.recv(timeout=120)
        child.requests.append(message)
        if message["type"] == "observe":
            await conn.send(observation_for(message, "observation"))


def spawner() -> FakeSpawner:
    return FakeSpawner(answering)
