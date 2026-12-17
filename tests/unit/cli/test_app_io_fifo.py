"""F180 AppIO task FIFO (contract § 1.3, M14): progress and result go out before the next `state` and before
`ended`; with an app that doesn't read, progress beyond PROGRESS_LIMIT is dropped and counted, a result is
never dropped, and no write blocks the loop."""

import asyncio
import os
import socket
from typing import Any

import pytest

from hc.app import channel, task_messages
from hc.cli.app_io import PROGRESS_LIMIT
from unit.cli.test_app_io import Recorder, make, pair  # noqa: F401  (the fixture)

pytestmark = pytest.mark.timing  # a real socket, waited on with a loop-clock deadline

TID = "tsk_A1b2C3d4E5f6G7h8"
STATE = channel.State(seq=9, phase="ready", mode="rehearsal", agent_id="agt_cli", agent_name="cli")


def progress(step: int) -> task_messages.Progress:
    return task_messages.Progress(task=TID, agent="agt_cli", app="com.apple.Notes", step=step, verb="tap",
                                  kind="would_do", label=None)  # fmt: skip


RESULT = task_messages.Result(task=TID, agent="agt_cli", outcome="done", reason=None, planned=1, denied=0)


def fill(brain: socket.socket) -> None:
    brain.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    while True:
        try:
            os.write(brain.fileno(), b"y" * 65536)
        except BlockingIOError:
            return


async def read_until(app: socket.socket, marker: bytes) -> list[bytes]:
    app.setblocking(False)
    got = b""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 5
    while marker not in got:
        assert loop.time() < deadline
        try:
            got += app.recv(1 << 20)
        except BlockingIOError:
            await asyncio.sleep(0.01)
    lines = (line.lstrip(b"y") for line in got.split(b"\n"))  # the filler has no newline of its own
    return [line for line in lines if line.startswith(b"{")]


@pytest.mark.asyncio
async def test_order_is_fifo_then_state_then_ended(pair: Any) -> None:  # noqa: F811
    brain, app = pair
    io = make(brain, Recorder(), asyncio.get_running_loop())
    io.start()
    fill(brain)
    io.send_progress(progress(1))  # the socket is full: this one is in flight (partial)
    io.send_state(STATE)  # e.g. `working`
    io.send_result(RESULT)
    io.send_state(STATE)  # the `ready` after the result: latest wins, and it goes after the FIFO
    io.send_ended("stopped")
    lines = await read_until(app, b'"ended"')
    names = {b'"progress"': "p", b'"result"': "r", b'"state"': "s", b'"ended"': "e"}
    kinds = [next(v for k, v in names.items() if k in x) for x in lines]
    assert kinds == ["p", "r", "s", "e"]


@pytest.mark.asyncio
async def test_progress_overflow_is_dropped_and_counted_but_results_never(pair: Any) -> None:  # noqa: F811
    brain, app = pair
    io = make(brain, Recorder(), asyncio.get_running_loop())
    io.start()
    fill(brain)
    for step in range(1, PROGRESS_LIMIT + 11):  # each returns at once (the loop is never blocked)
        io.send_progress(progress(step))
    for _ in range(5):
        io.send_result(RESULT)
    io.send_ended("quit")
    assert io.dropped == 9  # one line was already in flight, PROGRESS_LIMIT were queued, the rest dropped
    lines = await read_until(app, b'"ended"')
    assert sum(b'"progress"' in x for x in lines) == PROGRESS_LIMIT + 1
    assert sum(b'"result"' in x for x in lines) == 5


@pytest.mark.asyncio
async def test_bad_messages_are_never_queued(pair: Any) -> None:  # noqa: F811
    brain, _ = pair
    io = make(brain, Recorder(), asyncio.get_running_loop())
    with pytest.raises(ValueError):
        io.send_progress(progress(0))
    assert not io.pending


@pytest.mark.asyncio
async def test_a_gone_app_drops_the_fifo(pair: Any) -> None:  # noqa: F811
    brain, app = pair
    io = make(brain, Recorder(), asyncio.get_running_loop(), grace=60.0)
    app.close()
    io.send_progress(progress(1))
    io.send_result(RESULT)
    assert not io.pending
