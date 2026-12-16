"""F043: TerminalPrompter on a real pseudo-terminal (os.openpty, offline; rev 2 items 3-5)."""

import asyncio
import contextlib
import os
import termios
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field

import pytest
import pytest_asyncio

from hc.session.confirm import TIMEOUT_S, Approved, Cancelled, CancelReason, ConfirmQueue, ConfirmResult
from hc.session.confirm_render import PROMPT
from hc.session.confirm_terminal import READ_LIMIT, TerminalPrompter
from unit.session.support import FakeAsyncClock, request, settle, wait_until

pytestmark = pytest.mark.asyncio


class Screen:
    """Stands in for /dev/tty: collects what the prompter writes."""

    def __init__(self) -> None:
        self.text = ""

    def write(self, data: str) -> int:
        self.text += data
        return len(data)

    def flush(self) -> None:
        pass

    def prompts(self) -> int:
        return self.text.count(PROMPT)


@dataclass
class Pty:
    master: int
    slave: int
    screen: Screen = field(default_factory=Screen)
    clock: FakeAsyncClock = field(default_factory=FakeAsyncClock)

    def type(self, data: bytes) -> None:
        os.write(self.master, data)

    def close_master(self) -> None:
        os.close(self.master)
        self.master = -1

    def queue(self) -> ConfirmQueue:
        return ConfirmQueue(TerminalPrompter(fd=self.slave, out=self.screen), clock=self.clock)


def _close(fd: int) -> None:
    if fd >= 0:
        with contextlib.suppress(OSError):
            os.close(fd)


@pytest_asyncio.fixture
async def pty() -> AsyncIterator[Pty]:
    """A pty whose slave plays the user's terminal: no echo, and CR kept as CR so `y\\r` is testable."""
    master, slave = os.openpty()
    attrs = termios.tcgetattr(slave)
    attrs[0] &= ~termios.ICRNL
    attrs[3] &= ~termios.ECHO
    termios.tcsetattr(slave, termios.TCSANOW, attrs)
    p = Pty(master, slave)
    loop = asyncio.get_running_loop()
    try:
        yield p
        assert loop.remove_reader(slave) is False, "a reader was left on the terminal fd"
    finally:
        loop.remove_reader(slave)
        _close(p.master)
        _close(slave)


@pytest.fixture
def pipe() -> Iterator[tuple[int, int]]:
    read, write = os.pipe()
    try:
        yield read, write
    finally:
        _close(read)
        _close(write)


async def answer(p: Pty, data: bytes | None, *, n: int = 1) -> ConfirmResult:
    queue = p.queue()
    task = asyncio.create_task(queue.submit(request(n)))
    await wait_until(lambda: p.screen.prompts() == 1)
    if data is None:
        p.close_master()
    else:
        p.type(data)
    return await asyncio.wait_for(task, 2)


@pytest.mark.parametrize("line", [b"y\n", b"Y\n"])
async def test_exact_y_approves(pty: Pty, line: bytes) -> None:
    assert await answer(pty, line) == Approved(action_id="act_1", decision_id="dec_1")


@pytest.mark.parametrize("line", [b"yes\n", b" y\n", b"y y\n", b"\n", b"y\r\n", b"Y\r\n", b"\x1by\n"])
async def test_anything_else_cancels(pty: Pty, line: bytes) -> None:
    assert await answer(pty, line) == Cancelled(CancelReason.OTHER_INPUT)


async def test_n_declines(pty: Pty) -> None:
    assert await answer(pty, b"n\n") == Cancelled(CancelReason.DECLINED)


async def test_eof_cancels(pty: Pty) -> None:
    assert await answer(pty, None) == Cancelled(CancelReason.OTHER_INPUT)


async def test_line_buffered_before_the_prompt_is_discarded(pty: Pty) -> None:
    pty.type(b"y\n")
    clock = pty.clock
    task = asyncio.create_task(pty.queue().submit(request()))
    await wait_until(lambda: pty.screen.prompts() == 1 and clock.sleepers == 1)
    await asyncio.sleep(0.02)  # the stale line would have been read by now
    assert not task.done()
    clock.advance(TIMEOUT_S)
    assert await task == Cancelled(CancelReason.TIMEOUT)


async def test_line_typed_after_a_timeout_does_not_approve_the_next_prompt(pty: Pty) -> None:
    clock = pty.clock
    queue = pty.queue()
    a = asyncio.create_task(queue.submit(request(1)))
    b = asyncio.create_task(queue.submit(request(2, agent="Bob", agent_id="agt_bob")))
    await wait_until(lambda: pty.screen.prompts() == 1 and clock.sleepers == 1)
    clock.advance(TIMEOUT_S)
    pty.type(b"y\n")  # typed after prompt 1 timed out, before prompt 2 is shown
    assert await a == Cancelled(CancelReason.TIMEOUT)
    await wait_until(lambda: pty.screen.prompts() == 2 and clock.sleepers == 1)
    await asyncio.sleep(0.02)
    assert not b.done()
    clock.advance(TIMEOUT_S)
    assert await b == Cancelled(CancelReason.TIMEOUT)


async def test_two_quick_y_lines_approve_at_most_the_first(pty: Pty) -> None:
    clock = pty.clock
    queue = pty.queue()
    a = asyncio.create_task(queue.submit(request(1)))
    b = asyncio.create_task(queue.submit(request(2, agent="Bob", agent_id="agt_bob")))
    await wait_until(lambda: pty.screen.prompts() == 1)
    pty.type(b"y\ny\n")
    assert isinstance(await a, Approved)
    await wait_until(lambda: pty.screen.prompts() == 2 and clock.sleepers == 1)
    await asyncio.sleep(0.02)
    assert not b.done()
    clock.advance(TIMEOUT_S)
    assert await b == Cancelled(CancelReason.TIMEOUT)


async def test_stop_during_a_prompt_removes_the_reader_and_says_so(pty: Pty) -> None:
    queue = pty.queue()
    task = asyncio.create_task(queue.submit(request()))
    await wait_until(lambda: pty.screen.prompts() == 1)
    queue.cancel_all()
    assert await task == Cancelled(CancelReason.STOPPED)
    await settle()
    assert asyncio.get_running_loop().remove_reader(pty.slave) is False
    assert "stopped" in pty.screen.text.rsplit(PROMPT, 1)[1]


async def test_read_over_4_kib_cancels(pty: Pty) -> None:
    assert READ_LIMIT == 4096
    attrs = termios.tcgetattr(pty.slave)
    attrs[3] &= ~termios.ICANON  # canonical mode caps lines in the kernel; raw mode lets a long one through
    termios.tcsetattr(pty.slave, termios.TCSANOW, attrs)
    os.set_blocking(pty.master, False)
    task = asyncio.create_task(pty.queue().submit(request()))
    await wait_until(lambda: pty.screen.prompts() == 1)
    data = b"y" * (READ_LIMIT + 1)
    while data and not task.done():
        with contextlib.suppress(BlockingIOError):
            data = data[os.write(pty.master, data[:256]) :]
        await asyncio.sleep(0.001)
    assert await asyncio.wait_for(task, 2) == Cancelled(CancelReason.OTHER_INPUT)


async def test_not_a_tty_cancels_without_reading(pipe: tuple[int, int]) -> None:
    read, write = pipe
    os.write(write, b"y\n")
    screen = Screen()
    queue = ConfirmQueue(TerminalPrompter(fd=read, out=screen), clock=FakeAsyncClock())
    assert await queue.submit(request()) == Cancelled(CancelReason.OTHER)
    assert os.read(read, 10) == b"y\n"  # never read by the prompter


async def test_prompt_goes_to_the_terminal_never_stdout(pty: Pty, capsys: pytest.CaptureFixture[str]) -> None:
    def no_tty() -> object:
        raise OSError("no controlling terminal")

    prompter = TerminalPrompter(fd=pty.slave, open_tty=no_tty)
    task = asyncio.create_task(ConfirmQueue(prompter, clock=pty.clock).submit(request()))
    seen = {"out": "", "err": ""}

    def capture() -> bool:
        got = capsys.readouterr()
        seen["out"] += got.out
        seen["err"] += got.err
        return PROMPT in seen["err"]

    await wait_until(capture)
    pty.type(b"y\n")
    assert isinstance(await asyncio.wait_for(task, 2), Approved)
    capture()
    assert seen["out"] == "" and seen["err"].count(PROMPT) == 1
