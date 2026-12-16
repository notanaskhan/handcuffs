"""Terminal Prompter for CLI confirmations (F043; plan.md 5.4: the CLI asks in the terminal before Phase 4).

- stdin must be a terminal; anything else (a pipe, a file) answers UNAVAILABLE, so piped input can never
  approve. Only injected test Prompters bypass this.
- Pending input is flushed (`tcflush(TCIFLUSH)`) right before each prompt is shown, so type-ahead and lines
  left over from an earlier prompt are discarded.
- The line is read with `loop.add_reader` on the fd: no thread, nothing blocks, and cancelling the ask
  removes the reader. A reader exists only while its prompt is active, so every line belongs to the prompt
  that was showing when it arrived; bytes after the first newline are dropped.
- At most READ_LIMIT bytes are read for one answer; a longer line answers TOO_LONG (which cancels).
- The prompt goes to /dev/tty, or to stderr when there is none; never to stdout.
The timeout is not here: ConfirmQueue enforces it around every Prompter.
"""

import asyncio
import os
import sys
import termios
from collections.abc import Callable
from typing import Final, Protocol

from hc.session.confirm_types import Answer, NoAnswer

READ_LIMIT: Final = 4096


class Writer(Protocol):
    def write(self, data: str, /) -> int: ...

    def flush(self) -> None: ...


def _open_tty() -> Writer:
    return open("/dev/tty", "w", encoding="utf-8")  # kept open for the prompter's lifetime


class TerminalPrompter:
    def __init__(
        self,
        fd: int | None = None,
        out: Writer | None = None,
        open_tty: Callable[[], Writer] = _open_tty,
    ) -> None:
        self._fd = fd
        self._out = out
        self._open_tty = open_tty
        self._owned: Writer | None = None

    async def ask(self, rendered: str) -> Answer:
        fd = self._input_fd()
        if fd is None or not os.isatty(fd):
            return NoAnswer.UNAVAILABLE
        try:
            termios.tcflush(fd, termios.TCIFLUSH)
        except termios.error:
            return NoAnswer.UNAVAILABLE
        self._show(rendered)
        loop = asyncio.get_running_loop()
        answer: asyncio.Future[Answer] = loop.create_future()
        buffer = bytearray()

        def on_readable() -> None:
            if answer.done():
                return
            try:
                chunk = os.read(fd, READ_LIMIT - len(buffer))
            except BlockingIOError:
                return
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

    def notice(self, line: str) -> None:
        self._show("\n" + line + "\n")

    def close(self) -> None:
        owned, self._owned = self._owned, None
        close = getattr(owned, "close", None)
        if callable(close):
            close()

    def _input_fd(self) -> int | None:
        if self._fd is not None:
            return self._fd
        try:
            return sys.stdin.fileno()
        except AttributeError, OSError, ValueError:
            return None

    def _writer(self) -> Writer:
        if self._out is not None:
            return self._out
        if self._owned is None:
            try:
                self._owned = self._open_tty()
            except OSError:
                self._owned = None
        return self._owned if self._owned is not None else sys.stderr

    def _show(self, text: str) -> None:
        out = self._writer()
        out.write(text)
        out.flush()
