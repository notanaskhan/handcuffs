"""F101 AppIO: the brain's end of the app channel. Lines are decoded off the loop; EOF reaches the loop and
starts the lifeline hard exit (M21/M39); a bad line is reported once (M19); writes never block and the outbox
is latest-wins (M14/M20); a gone app drops what is pending."""

import asyncio
import os
import socket
import threading
from collections.abc import Iterator
from typing import Any

import pytest

from hc.app import channel
from hc.cli.app_io import EXIT_LIFELINE, AppIO

pytestmark = pytest.mark.timing  # real threads and a real socket, waited on with a loop-clock deadline


class Recorder:
    def __init__(self) -> None:
        self.messages: list[channel.AppMessage] = []
        self.errors = 0
        self.eofs = 0
        self.exits: list[int] = []
        self.slept: list[float] = []
        self.exited = threading.Event()

    def exit_now(self, code: int) -> None:
        self.exits.append(code)
        self.exited.set()


STARTED: list[AppIO] = []


@pytest.fixture
def pair() -> Iterator[tuple[socket.socket, socket.socket]]:
    """The app's end is closed first, so every reader thread sees EOF and ends before the brain's fd is
    closed (a thread still in select() could otherwise read a later test's reused fd)."""
    brain, app = socket.socketpair()
    yield brain, app
    app.close()
    for io in STARTED:
        if io.thread is not None:
            io.thread.join(5)
            assert not io.thread.is_alive()
    STARTED.clear()
    brain.close()


def make(brain: socket.socket, rec: Recorder, loop: asyncio.AbstractEventLoop, grace: float = 0.0) -> AppIO:
    io = AppIO(brain.fileno(), loop, on_message=rec.messages.append,
               on_error=lambda: setattr(rec, "errors", rec.errors + 1),
               on_eof=lambda: setattr(rec, "eofs", rec.eofs + 1), grace_s=grace, exit_now=rec.exit_now,
               sleep=rec.slept.append)  # fmt: skip
    STARTED.append(io)
    return io


async def until(check: Any, timeout: float = 5.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not check():
        assert loop.time() < deadline, "timed out"
        await asyncio.sleep(0.005)


@pytest.mark.asyncio
async def test_lines_are_decoded_in_order_even_split_across_reads(pair: Any) -> None:
    brain, app = pair
    rec = Recorder()
    make(brain, rec, asyncio.get_running_loop()).start()
    app.sendall(
        b'{"v":1,"type":"task","body":{"id":"tsk_A1b2C3d4E5f6G7h8","text":"hi","app":"com.apple.Notes"}}'
        b'\n{"v":1,"ty'
    )
    await asyncio.sleep(0.05)
    app.sendall(b'pe":"stop","body":{}}\n')
    await until(lambda: len(rec.messages) == 2)
    assert rec.messages == [
        channel.Task(id="tsk_A1b2C3d4E5f6G7h8", text="hi", app="com.apple.Notes"),
        channel.Stop(),
    ]


@pytest.mark.asyncio
async def test_eof_reaches_the_loop_then_the_lifeline_exits(pair: Any) -> None:
    brain, app = pair
    rec = Recorder()
    make(brain, rec, asyncio.get_running_loop(), grace=2.0).start()
    app.close()
    await until(lambda: rec.eofs == 1)
    await until(rec.exited.is_set)
    assert rec.slept == [2.0] and rec.exits == [EXIT_LIFELINE]


@pytest.mark.asyncio
async def test_a_bad_line_is_reported_once_and_nothing_after_it_is_decoded(pair: Any) -> None:
    brain, app = pair
    rec = Recorder()
    make(brain, rec, asyncio.get_running_loop()).start()
    app.sendall(b'{"v":1,"type":"stop","body":{"live":true}}\n{"v":1,"type":"stop","body":{}}\n')
    await until(lambda: rec.errors == 1)
    await asyncio.sleep(0.05)
    assert rec.messages == [] and rec.errors == 1
    app.close()  # the lifeline still works after a bad line
    await until(rec.exited.is_set)


@pytest.mark.asyncio
async def test_an_endless_line_is_an_error(pair: Any) -> None:
    brain, app = pair
    rec = Recorder()
    make(brain, rec, asyncio.get_running_loop()).start()
    app.setblocking(False)
    chunk = b"x" * 8192
    sent = 0
    while sent <= channel.MAX_LINE + 8192:
        try:
            sent += app.send(chunk)
        except BlockingIOError:
            await asyncio.sleep(0.01)
    await until(lambda: rec.errors == 1)


STATE = channel.State(seq=1, phase="ready", mode="rehearsal", agent_id="agt_cli", agent_name="cli")


@pytest.mark.asyncio
async def test_writes_never_block_and_the_newest_state_wins(pair: Any) -> None:
    brain, app = pair
    rec = Recorder()
    io = make(brain, rec, asyncio.get_running_loop())
    io.start()
    assert not os.get_blocking(brain.fileno())  # start() made it non-blocking: the fill below can't hang
    brain.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    # fill the socket: the app reads nothing
    filler = b"y" * 65536
    while True:
        try:
            os.write(brain.fileno(), filler)
        except BlockingIOError:
            break
    for seq in range(1, 200):  # returns at once every time (M20)
        io.send_state(channel.State(seq=seq, phase="ready", mode="rehearsal", agent_id="agt_cli",
                                    agent_name="cli"))  # fmt: skip
    io.send_ended("stopped")
    assert io.pending
    app.setblocking(False)
    got = b""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 5
    while b'"ended"' not in got:
        assert loop.time() < deadline
        try:
            got += app.recv(1 << 20)
        except BlockingIOError:
            await asyncio.sleep(0.01)
    lines = [line for line in got.split(b"\n") if line.startswith(b"{")]
    states = [line for line in lines if b'"state"' in line]
    assert len(states) == 1 and b'"seq":199' in states[0]  # only the newest unsent snapshot
    assert lines[-1] == channel.encode_ended("stopped").rstrip(b"\n")


@pytest.mark.asyncio
async def test_a_gone_app_drops_everything_pending(pair: Any) -> None:
    brain, app = pair
    rec = Recorder()
    io = make(brain, rec, asyncio.get_running_loop(), grace=60.0)
    app.close()
    io.send_state(STATE)  # EPIPE: no raise, nothing pending
    io.send_ended("quit")
    assert not io.pending
    await io.drain(0.1)
