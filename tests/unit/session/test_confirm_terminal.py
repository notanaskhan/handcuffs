"""F043: TerminalPrompter on a real pseudo-terminal (os.openpty, offline; rev 2 items 3-5, security fixes)."""

import asyncio
import contextlib
import fcntl
import os
import struct
import termios
from collections.abc import AsyncIterator, Iterator

import pytest
import pytest_asyncio

from hc.session.confirm import TIMEOUT_S, Approved, Cancelled, CancelReason, ConfirmQueue, ConfirmResult
from hc.session.confirm_render import PROMPT
from hc.session.confirm_terminal import DWELL_S, READ_LIMIT, TerminalPrompter, is_foreground
from unit.session.pty_support import Pty, close_pty, open_pty
from unit.session.support import FakeAsyncClock, request, settle, wait_until

pytestmark = pytest.mark.asyncio
OTHER = Cancelled(CancelReason.OTHER)


@pytest_asyncio.fixture
async def pty() -> AsyncIterator[Pty]:
    p = open_pty()
    try:
        yield p
    finally:
        leaks = close_pty(p)
    assert leaks == []


@pytest_asyncio.fixture
async def other_pty() -> AsyncIterator[Pty]:
    p = open_pty()
    try:
        yield p
    finally:
        close_pty(p)


@pytest.fixture
def pipe() -> Iterator[tuple[int, int]]:
    read, write = os.pipe()
    try:
        yield read, write
    finally:
        os.close(read)
        os.close(write)


async def answer(p: Pty, data: bytes | None) -> ConfirmResult:
    task = asyncio.create_task(p.queue().submit(request(1)))
    await p.shown()
    if data is None:
        p.close_master()
    else:
        p.type(data)
    return await asyncio.wait_for(task, 2)


@pytest.mark.parametrize("line", [b"y\n", b"Y\n"])
async def test_exact_y_approves(pty: Pty, line: bytes, capsys: pytest.CaptureFixture[str]) -> None:
    assert await asyncio.wait_for(answer(pty, line), 2) == Approved(action_id="act_1", decision_id="dec_1")
    assert PROMPT in pty.text()
    assert capsys.readouterr() == ("", "")  # the prompt went to the terminal, never stdout or stderr


@pytest.mark.parametrize("line", [b"yes\n", b" y\n", b"y y\n", b"\n", b"y\r\n", b"Y\r\n", b"\x1by\n"])
async def test_anything_else_cancels(pty: Pty, line: bytes) -> None:
    assert await asyncio.wait_for(answer(pty, line), 2) == Cancelled(CancelReason.OTHER_INPUT)


async def test_n_declines(pty: Pty) -> None:
    assert await asyncio.wait_for(answer(pty, b"n\n"), 2) == Cancelled(CancelReason.DECLINED)


async def test_eof_cancels(pty: Pty) -> None:
    assert await asyncio.wait_for(answer(pty, None), 2) == Cancelled(CancelReason.OTHER_INPUT)


async def test_y_typed_during_the_dwell_does_not_approve(pty: Pty) -> None:
    clock = pty.clock
    task = asyncio.create_task(pty.queue().submit(request()))
    await wait_until(lambda: pty.prompts() == 1 and clock.sleepers == 2)
    pty.type(b"y\n")  # the prompt only just appeared: too fast to have been read
    await asyncio.sleep(0.02)
    clock.advance(DWELL_S)
    await wait_until(lambda: clock.sleepers == 1)
    await asyncio.sleep(0.02)
    assert not task.done()
    clock.advance(TIMEOUT_S)
    assert await asyncio.wait_for(task, 2) == Cancelled(CancelReason.TIMEOUT)


async def test_line_buffered_before_the_prompt_is_discarded(pty: Pty) -> None:
    pty.type(b"y\n")
    task = asyncio.create_task(pty.queue().submit(request()))
    await pty.shown()
    await asyncio.sleep(0.02)  # the stale line would have been read by now
    assert not task.done()
    pty.clock.advance(TIMEOUT_S)
    assert await asyncio.wait_for(task, 2) == Cancelled(CancelReason.TIMEOUT)


async def test_line_typed_after_a_timeout_does_not_approve_the_next_prompt(pty: Pty) -> None:
    clock = pty.clock
    queue = pty.queue()
    a = asyncio.create_task(queue.submit(request(1)))
    b = asyncio.create_task(queue.submit(request(2, agent="Bob", agent_id="agt_bob")))
    await pty.shown(1)
    clock.advance(TIMEOUT_S)
    pty.type(b"y\n")  # typed after prompt 1 timed out, before prompt 2 is shown
    assert await asyncio.wait_for(a, 2) == Cancelled(CancelReason.TIMEOUT)
    await pty.shown(2)
    await asyncio.sleep(0.02)
    assert not b.done()
    clock.advance(TIMEOUT_S)
    assert await asyncio.wait_for(b, 2) == Cancelled(CancelReason.TIMEOUT)


async def test_two_quick_y_lines_approve_at_most_the_first(pty: Pty) -> None:
    queue = pty.queue()
    a = asyncio.create_task(queue.submit(request(1)))
    b = asyncio.create_task(queue.submit(request(2, agent="Bob", agent_id="agt_bob")))
    await pty.shown(1)
    pty.type(b"y\ny\n")
    assert isinstance(await asyncio.wait_for(a, 2), Approved)
    await pty.shown(2)
    await asyncio.sleep(0.02)
    assert not b.done()
    pty.clock.advance(TIMEOUT_S)
    assert await asyncio.wait_for(b, 2) == Cancelled(CancelReason.TIMEOUT)


async def test_stop_during_a_prompt_removes_the_reader_and_says_so(pty: Pty) -> None:
    queue = pty.queue()
    task = asyncio.create_task(queue.submit(request()))
    await pty.shown()
    queue.cancel_all()
    assert await asyncio.wait_for(task, 2) == Cancelled(CancelReason.STOPPED)
    await wait_until(lambda: "stopped" in pty.text().rsplit(PROMPT, 1)[1])


async def test_partial_line_waits_for_the_newline_and_spurious_wakeups_are_ignored(
    pty: Pty, monkeypatch: pytest.MonkeyPatch
) -> None:
    pty.set_mode(canonical=False)
    real_read = os.read
    spurious = {"left": 1}

    def read(fd: int, n: int) -> bytes:
        if fd != pty.master and spurious["left"]:
            spurious["left"] -= 1
            raise BlockingIOError
        return real_read(fd, n)

    monkeypatch.setattr("hc.session.confirm_terminal.os.read", read)
    task = asyncio.create_task(pty.queue().submit(request()))
    await pty.shown()
    pty.type(b"y")
    await asyncio.sleep(0.02)
    pty.type(b"y")
    await asyncio.sleep(0.02)
    assert not task.done() and spurious["left"] == 0
    pty.type(b"\n")
    assert await asyncio.wait_for(task, 2) == Cancelled(CancelReason.OTHER_INPUT)  # the line was "yy"


async def test_raw_mode_return_never_approves(pty: Pty) -> None:
    pty.set_mode(canonical=False)  # Return sends CR and no NL ever arrives: stays pending, fails closed
    task = asyncio.create_task(pty.queue().submit(request()))
    await pty.shown()
    pty.type(b"y\r")
    await asyncio.sleep(0.02)
    assert not task.done()
    pty.clock.advance(TIMEOUT_S)
    assert await asyncio.wait_for(task, 2) == Cancelled(CancelReason.TIMEOUT)


async def test_read_over_4_kib_cancels(pty: Pty) -> None:
    assert READ_LIMIT == 4096
    pty.set_mode(canonical=False)  # canonical mode caps lines in the kernel; raw mode lets a long one through
    os.set_blocking(pty.master, False)
    task = asyncio.create_task(pty.queue().submit(request()))
    await pty.shown()
    data = b"y" * (READ_LIMIT + 1)
    while data and not task.done():
        with contextlib.suppress(BlockingIOError):
            data = data[os.write(pty.master, data[:256]) :]
        await asyncio.sleep(0.001)
    assert await asyncio.wait_for(task, 2) == Cancelled(CancelReason.OTHER_INPUT)


async def test_text_wraps_at_the_terminal_width(pty: Pty) -> None:
    fcntl.ioctl(pty.slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 40, 0, 0))
    task = asyncio.create_task(pty.queue().submit(request(text="x" * 100)))
    await pty.shown()
    assert "│ " + "x" * 37 in pty.text() and "x" * 38 not in pty.text()
    pty.type(b"n\n")
    await asyncio.wait_for(task, 2)


async def test_background_process_cannot_be_asked_and_input_is_not_touched(pty: Pty) -> None:
    pty.type(b"y\n")
    queue = ConfirmQueue(pty.prompter(foreground=lambda fd: False), clock=pty.clock)
    assert await asyncio.wait_for(queue.submit(request()), 2) == OTHER
    assert PROMPT not in pty.text()
    os.set_blocking(pty.slave, False)
    assert os.read(pty.slave, 10) == b"y\n"  # no tcflush (which would stop a background job with SIGTTOU)


async def test_a_terminal_we_do_not_control_is_not_foreground(pty: Pty) -> None:
    fd = pty.opener()
    try:
        assert is_foreground(fd) is False
    finally:
        os.close(fd)


async def test_stdin_on_another_terminal_cancels(pty: Pty, other_pty: Pty) -> None:
    prompter = TerminalPrompter(
        clock=pty.clock, opener=pty.opener, stdin_fd=other_pty.slave, foreground=lambda fd: True
    )
    assert await asyncio.wait_for(ConfirmQueue(prompter, clock=pty.clock).submit(request()), 2) == OTHER
    assert PROMPT not in pty.text()


async def test_piped_stdin_cancels_without_reading(pty: Pty, pipe: tuple[int, int]) -> None:
    read, write = pipe
    os.write(write, b"y\n")
    prompter = TerminalPrompter(clock=pty.clock, opener=pty.opener, stdin_fd=read, foreground=lambda fd: True)
    assert await asyncio.wait_for(ConfirmQueue(prompter, clock=pty.clock).submit(request()), 2) == OTHER
    assert os.read(read, 10) == b"y\n"


async def test_no_dev_tty_cancels_and_never_falls_back_to_stderr(
    pipe: tuple[int, int], capsys: pytest.CaptureFixture[str]
) -> None:
    def no_tty() -> int:
        raise OSError("Device not configured")

    prompter = TerminalPrompter(clock=FakeAsyncClock(), opener=no_tty, stdin_fd=pipe[0])
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())
    assert await asyncio.wait_for(queue.submit(request()), 2) == OTHER
    assert (
        await asyncio.wait_for(ConfirmQueue(prompter).submit(request(2, text="x" * (64 * 1024 + 1))), 2)
        == OTHER
    )
    await settle()
    assert capsys.readouterr() == ("", "")


async def test_a_prompt_bigger_than_the_terminal_buffer_is_written_in_full(pty: Pty) -> None:
    text = "\n".join(
        f"line {i:05d}" for i in range(5000)
    )  # ~55 KB: the non-blocking write must wait for room
    task = asyncio.create_task(pty.queue().submit(request(text=text)))
    await pty.shown()
    assert "line 04999" in pty.text() and pty.text().count("│ line ") == 5000
    pty.type(b"y\n")
    assert isinstance(await asyncio.wait_for(task, 2), Approved)


async def test_raw_mode_two_lines_in_one_read_approve_only_the_first(pty: Pty) -> None:
    pty.set_mode(canonical=False)  # both lines arrive in one read; bytes after the first newline are dropped
    queue = pty.queue()
    a = asyncio.create_task(queue.submit(request(1)))
    b = asyncio.create_task(queue.submit(request(2, agent="Bob", agent_id="agt_bob")))
    await pty.shown(1)
    pty.type(b"y\ny\n")
    assert isinstance(await asyncio.wait_for(a, 2), Approved)
    await pty.shown(2)
    await asyncio.sleep(0.02)
    assert not b.done()
    pty.clock.advance(TIMEOUT_S)
    assert await asyncio.wait_for(b, 2) == Cancelled(CancelReason.TIMEOUT)
