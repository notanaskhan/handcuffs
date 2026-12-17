"""Terminal Prompter for CLI confirmations (F043; plan.md 5.4: the CLI asks in the terminal before Phase 4).

- One terminal: the prompter opens /dev/tty itself (O_RDWR | O_NONBLOCK | O_NOCTTY) and both writes the
  prompt to it and reads the answer from it. Without /dev/tty it answers UNAVAILABLE (cancel); it never
  falls back to stderr and never writes to stdout.
- stdin must be that same terminal (same device), so piped or redirected input can never approve. Only
  injected test Prompters bypass this.
- A background job (terminal foreground process group isn't ours) answers UNAVAILABLE before touching the
  terminal, so tcflush can't stop us with SIGTTOU.
- Pending input is flushed before the prompt is shown, then again after a DWELL_S pause, and only then is
  the answer read: type-ahead, lines left over from an earlier prompt, and a `y` typed before the prompt
  could have been read all are discarded.
- The line is read with `loop.add_reader` on the non-blocking fd: no thread, a spurious wakeup
  (BlockingIOError) just keeps waiting, and cancelling the ask removes the reader. A reader exists only
  while its prompt is active, so every line belongs to the prompt that was showing when it arrived; bytes
  after the first newline are dropped. At most READ_LIMIT bytes are read for one answer (TOO_LONG cancels).
- A terminal in raw (non-canonical) mode can't approve: Return sends CR with no NL, so the line stays
  pending until the timeout cancels it (fails closed).
The timeout is not here: ConfirmQueue enforces it around every Prompter.

Heads-up (F044, `countdown`): same terminal checks and first flush, then the card, then `shown()`, then the
dwell. The terminal stays in canonical mode (no mode switching), so an answer counts only once Enter is
pressed. At the end of the dwell, a complete line already waiting (FIONREAD > 0) means a line was entered
before the card could be read: NoAnswer.EARLY, which cancels. Then pending input is flushed, which drops a
partial line typed during the dwell; if it is finished with Enter later, the Enter arrives as an empty line,
which cancels. Documented residual: input typed during the dwell and never ended with Enter is lost, the
same "no Enter, no answer" limit as the whole countdown (the card says Enter is needed). `visible()` re-checks
the open terminal (still a tty, same device as stdin, foreground) for the queue at expiry.
"""

import asyncio
import fcntl
import os
import struct
import termios
from collections.abc import Callable
from typing import Final

from hc.session.confirm_render import DEFAULT_WIDTH
from hc.session.confirm_types import Answer, AsyncClock, LoopClock, NoAnswer

READ_LIMIT: Final = 4096
DWELL_S: Final = 0.4
TTY_FLAGS: Final = os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY


def open_tty() -> int:
    return os.open("/dev/tty", TTY_FLAGS)


def is_foreground(fd: int) -> bool:
    """Whether our process group is the terminal's foreground group (False on any error)."""
    try:
        return os.tcgetpgrp(fd) == os.getpgrp()
    except OSError:
        return False


def _columns(fd: int) -> int:
    try:
        return os.get_terminal_size(fd).columns or DEFAULT_WIDTH
    except OSError:
        return DEFAULT_WIDTH


class TerminalPrompter:
    def __init__(
        self,
        *,
        clock: AsyncClock | None = None,
        opener: Callable[[], int] = open_tty,
        stdin_fd: int = 0,
        foreground: Callable[[int], bool] = is_foreground,
    ) -> None:
        self._clock: AsyncClock = clock or LoopClock()
        self._opener = opener
        self._stdin_fd = stdin_fd
        self._foreground = foreground
        self._active: int | None = None  # the fd of the heads-up card on screen

    async def ask(self, show: Callable[[int], str]) -> Answer:
        fd = self._open()
        if fd is None:
            return NoAnswer.UNAVAILABLE
        try:
            return await self._ask(fd, show)
        finally:
            os.close(fd)

    async def countdown(self, show: Callable[[int], str], shown: Callable[[], None]) -> Answer:
        fd = self._open()
        if fd is None:
            return NoAnswer.UNAVAILABLE
        self._active = fd
        try:
            return await self._countdown(fd, show, shown)
        finally:
            self._active = None
            os.close(fd)

    def visible(self) -> bool:
        """The heads-up card's terminal is still open, a tty, stdin's device and in the foreground."""
        fd = self._active
        return fd is not None and self._usable(fd)

    def notice(self, line: str) -> None:
        """Best effort: written only if the terminal is usable now and takes it without waiting."""
        fd = self._open()
        if fd is None:
            return
        try:
            data = ("\n" + line + "\n").encode("utf-8")
            while data:
                data = data[os.write(fd, data) :]
        except OSError:
            pass
        finally:
            os.close(fd)

    def _open(self) -> int | None:
        try:
            fd = self._opener()
        except OSError:
            return None
        if not self._usable(fd):
            os.close(fd)
            return None
        return fd

    def _usable(self, fd: int) -> bool:
        try:
            return (
                os.isatty(fd)
                and os.isatty(self._stdin_fd)
                and os.fstat(self._stdin_fd).st_rdev == os.fstat(fd).st_rdev
                and self._foreground(fd) is True
            )
        except OSError:
            return False

    async def _countdown(self, fd: int, show: Callable[[int], str], shown: Callable[[], None]) -> Answer:
        try:
            termios.tcflush(fd, termios.TCIFLUSH)
        except termios.error:
            return NoAnswer.UNAVAILABLE
        await self._write(fd, show(_columns(fd)).encode("utf-8"))
        shown()
        await self._clock.sleep(DWELL_S)
        try:
            early = _pending(fd) > 0  # a complete line entered during the dwell
            termios.tcflush(fd, termios.TCIFLUSH)  # drops a partial line typed during the dwell
        except OSError, termios.error:
            return NoAnswer.UNAVAILABLE
        if early:
            return NoAnswer.EARLY
        return await self._read_line(fd)

    async def _ask(self, fd: int, show: Callable[[int], str]) -> Answer:
        try:
            termios.tcflush(fd, termios.TCIFLUSH)
        except termios.error:
            return NoAnswer.UNAVAILABLE
        await self._write(fd, show(_columns(fd)).encode("utf-8"))
        await self._clock.sleep(DWELL_S)
        try:
            termios.tcflush(fd, termios.TCIFLUSH)
        except termios.error:
            return NoAnswer.UNAVAILABLE
        return await self._read_line(fd)

    @staticmethod
    async def _read_line(fd: int) -> Answer:
        loop = asyncio.get_running_loop()
        answer: asyncio.Future[Answer] = loop.create_future()
        buffer = bytearray()

        def on_readable() -> None:
            if answer.done():
                return
            try:
                chunk = os.read(fd, READ_LIMIT - len(buffer))
            except BlockingIOError:
                return  # spurious wakeup: keep waiting
            except OSError:
                chunk = b""  # EIO once the terminal is gone: same as end of input
            if not chunk:
                answer.set_result(NoAnswer.EOF)
                return
            buffer.extend(chunk)
            end = buffer.find(b"\n")
            if end != -1:
                answer.set_result(bytes(buffer[: end + 1]))
            elif len(buffer) >= READ_LIMIT:
                answer.set_result(NoAnswer.TOO_LONG)

        loop.add_reader(fd, on_readable)
        try:
            return await answer
        finally:
            loop.remove_reader(fd)

    @staticmethod
    async def _write(fd: int, data: bytes) -> None:
        """Write all of `data` to the non-blocking fd, waiting for room when the terminal is full."""
        loop = asyncio.get_running_loop()
        view = memoryview(data)
        while view:
            try:
                view = view[os.write(fd, view) :]
                continue
            except BlockingIOError:
                pass
            room: asyncio.Future[None] = loop.create_future()
            loop.add_writer(fd, _wake, room)
            try:
                await room
            finally:
                loop.remove_writer(fd)


def _pending(fd: int) -> int:
    """Bytes the terminal would hand a read now. In canonical mode that is complete lines only."""
    return int(struct.unpack("i", fcntl.ioctl(fd, termios.FIONREAD, b"\0\0\0\0"))[0])


def _wake(room: asyncio.Future[None]) -> None:
    if not room.done():
        room.set_result(None)
