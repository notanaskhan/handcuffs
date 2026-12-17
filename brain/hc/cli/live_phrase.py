"""The `--live` phrase prompt (F036, ADR 0030).

Asked once per run, after every start refusal and before anything is spawned. stdin and stderr must be the
same terminal (`os.ttyname`), so `echo "go live" | hc run --live` never arms and the prompt is never hidden.
Type-ahead is flushed (`tcflush(TCIFLUSH)`) right before the prompt is written, so only what is typed after it
counts. One
line is read, at most PHRASE_MAX_BYTES (the rest of an over-long line is discarded and it never matches). hc
never re-prints, logs or records the typed line. Ctrl-C at the prompt is `Interrupted`.

The read runs before the Link installs its signal handlers, so Python's `default_int_handler` is put in place
around the blocking read (asyncio.run's own SIGINT handler would only cancel the task, never the read).
"""

import contextlib
import os
import signal
import termios
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Literal, TextIO

from hc.session import live_text

Answer = Literal["accepted", "wrong", "no_tty", "interrupted"]


@dataclass(frozen=True, slots=True)
class PhraseIO:
    """What the reader touches (tests pass a pty, or fakes)."""

    stdin_fd: int
    stderr: TextIO
    stderr_fd: int


PhraseReader = Callable[[str], Answer]


def ask(prompt: str, io: PhraseIO) -> Answer:
    if not (os.isatty(io.stdin_fd) and os.isatty(io.stderr_fd)):
        return "no_tty"
    try:  # security review LOW: the prompt and the answer are on the same terminal
        if os.ttyname(io.stdin_fd) != os.ttyname(io.stderr_fd):
            return "no_tty"
    except OSError:
        return "no_tty"
    try:
        with _interruptible():
            termios.tcflush(io.stdin_fd, termios.TCIFLUSH)  # drop type-ahead: only an answer to the prompt
            io.stderr.write(prompt)
            io.stderr.flush()
            line = _read_line(io.stdin_fd)
    except KeyboardInterrupt:
        return "interrupted"
    if line is None:
        return "wrong"
    return "accepted" if live_text.accepted(line) else "wrong"


def _read_line(fd: int) -> str | None:
    """One line, at most PHRASE_MAX_BYTES; None for EOF before the line end, an over-long line or bad
    UTF-8."""
    data = bytearray()
    too_long = False
    while True:
        chunk = os.read(fd, 1)
        if not chunk:
            return None  # EOF before the line end: never an answer
        if chunk == b"\n":
            break
        if len(data) >= live_text.PHRASE_MAX_BYTES:
            too_long = True  # keep reading (and dropping) up to the line end
            continue
        data += chunk
    if too_long:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


@contextlib.contextmanager
def _interruptible() -> Iterator[None]:
    if threading.current_thread() is not threading.main_thread():
        yield  # signals only reach the main thread
        return
    previous = signal.getsignal(signal.SIGINT)
    signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)


def tty_reader(stdin: TextIO, stderr: TextIO) -> PhraseReader:
    """The CLI's reader: the real stdin and stderr. A stream without a file descriptor is not a terminal."""

    def read(prompt: str) -> Answer:
        try:
            io = PhraseIO(stdin_fd=stdin.fileno(), stderr=stderr, stderr_fd=stderr.fileno())
        except OSError, ValueError:  # io.UnsupportedOperation is both
            return "no_tty"
        return ask(prompt, io)

    return read
