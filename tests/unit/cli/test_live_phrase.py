"""F036: the `--live` phrase prompt (hc.cli.live_phrase, Rev 2 item 5). Real pseudo-terminals (os.openpty), no
real user: the test types into the pty's master side. Offline."""

import io
import os
import signal
import threading
import time
from collections.abc import Iterator

import pytest

from hc.cli.live_phrase import Answer, PhraseIO, ask, tty_reader
from hc.session import live_text

PROMPT = live_text.prompt("cli", "Notes")


class Pty:
    def __init__(self) -> None:
        self.master, self.slave = os.openpty()
        self.err = os.fdopen(os.dup(self.slave), "w", encoding="utf-8")
        self.seen = b""

    def io(self, stderr_fd: int | None = None) -> PhraseIO:
        return PhraseIO(
            stdin_fd=self.slave, stderr=self.err, stderr_fd=self.slave if stderr_fd is None else stderr_fd
        )

    def type(self, data: bytes) -> None:
        os.write(self.master, data)

    def wait_for_prompt(self, timeout: float = 3.0) -> None:
        deadline = time.monotonic() + timeout
        while b"anything else rehearses" not in self.seen:
            assert time.monotonic() < deadline, self.seen
            self.seen += os.read(self.master, 4096)

    def close(self) -> None:
        self.err.close()
        for fd in (self.master, self.slave):
            os.close(fd)


@pytest.fixture
def pty() -> Iterator[Pty]:
    p = Pty()
    yield p
    p.close()


def ask_in_thread(pty: Pty, io: PhraseIO | None = None) -> tuple[threading.Thread, list[Answer]]:
    out: list[Answer] = []
    thread = threading.Thread(target=lambda: out.append(ask(PROMPT, io or pty.io())), daemon=True)
    thread.start()
    return thread, out


@pytest.mark.parametrize("line", [b"go live\n", b"  GO LIVE \n", b"Go Live\n", b"\tgo live\t\n"])
def test_the_phrase_is_accepted(pty: Pty, line: bytes) -> None:
    thread, out = ask_in_thread(pty)
    pty.wait_for_prompt()
    pty.type(line)
    thread.join(3)
    assert out == ["accepted"]


@pytest.mark.parametrize(
    "line",
    [b"go  live\n", b"golive\n", b"live\n", b"\n", b"go live please\n", b"yes\n", b"\x1b[Ago live\n",
     b"go live" + b" " * 60 + b"x\n", b"g" * 200 + b"\n", b"go liv\xff\n"],
)  # fmt: skip
def test_anything_else_is_wrong(pty: Pty, line: bytes) -> None:
    thread, out = ask_in_thread(pty)
    pty.wait_for_prompt()
    pty.type(line)
    thread.join(3)
    assert out == ["wrong"]


def test_a_65_byte_line_is_wrong_even_if_it_starts_with_the_phrase(pty: Pty) -> None:
    line = b"go live" + b" " * (live_text.PHRASE_MAX_BYTES - 7 + 1) + b"\n"
    assert len(line.rstrip(b"\n")) == live_text.PHRASE_MAX_BYTES + 1
    thread, out = ask_in_thread(pty)
    pty.wait_for_prompt()
    pty.type(line)
    thread.join(3)
    assert out == ["wrong"]


def test_eof_before_the_line_end_is_wrong(pty: Pty) -> None:
    thread, out = ask_in_thread(pty)
    pty.wait_for_prompt()
    pty.type(b"go live\x04")  # ^D after text: read returns the bytes, then EOF without a newline
    pty.type(b"\x04")
    thread.join(3)
    assert out == ["wrong"]


def test_type_ahead_is_flushed(pty: Pty) -> None:
    """Rev 2 item 5a / mutant (m): `go live` typed before the prompt appears never counts."""
    pty.type(b"go live\n")
    time.sleep(0.05)  # the line discipline has the type-ahead
    thread, out = ask_in_thread(pty)
    pty.wait_for_prompt()
    pty.type(b"nope\n")
    thread.join(3)
    assert out == ["wrong"]


def test_the_answer_after_type_ahead_still_counts(pty: Pty) -> None:
    pty.type(b"garbage\n")
    time.sleep(0.05)
    thread, out = ask_in_thread(pty)
    pty.wait_for_prompt()
    pty.type(b"go live\n")
    thread.join(3)
    assert out == ["accepted"]


def test_stdin_not_a_terminal(pty: Pty) -> None:
    r, w = os.pipe()
    try:
        assert ask(PROMPT, PhraseIO(stdin_fd=r, stderr=pty.err, stderr_fd=pty.slave)) == "no_tty"
    finally:
        os.close(r)
        os.close(w)
    assert b"go live" not in _drain(pty.master)  # nothing was prompted


def test_stderr_not_a_terminal(pty: Pty) -> None:
    """Rev 2 item 5b: the prompt is never hidden; stderr redirected -> no prompt, no read."""
    r, w = os.pipe()
    try:
        assert ask(PROMPT, pty.io(stderr_fd=w)) == "no_tty"
    finally:
        os.close(r)
        os.close(w)


def test_streams_without_descriptors_are_not_terminals() -> None:
    assert tty_reader(io.StringIO(), io.StringIO())(PROMPT) == "no_tty"


def test_ctrl_c_at_the_prompt_is_interrupted(pty: Pty) -> None:
    """In the main thread, SIGINT during the blocking read raises KeyboardInterrupt -> `interrupted`; the
    previous handler is put back."""
    before = signal.getsignal(signal.SIGINT)

    def poke() -> None:
        pty.wait_for_prompt()
        os.kill(os.getpid(), signal.SIGINT)

    threading.Thread(target=poke, daemon=True).start()
    assert ask(PROMPT, pty.io()) == "interrupted"
    assert signal.getsignal(signal.SIGINT) is before


def test_the_typed_line_is_never_reprinted(pty: Pty) -> None:
    """Rev 2 item 5c: hc writes only the prompt; the typed line reaches the screen only via the terminal's
    own echo (once)."""
    thread, out = ask_in_thread(pty)
    pty.wait_for_prompt()
    pty.type(b"CANARY-phrase-7\n")
    thread.join(3)
    seen = pty.seen + _drain(pty.master)
    assert seen.count(b"CANARY-phrase-7") == 1  # the tty echo only
    assert out == ["wrong"]


def _drain(fd: int) -> bytes:
    os.set_blocking(fd, False)
    data = b""
    try:
        while chunk := os.read(fd, 4096):
            data += chunk
    except BlockingIOError, OSError:
        pass
    finally:
        os.set_blocking(fd, True)
    return data


def test_prompt_and_answer_on_different_terminals_is_no_tty(pty: Pty) -> None:
    """Security review LOW: stdin and stderr must be the same terminal (os.ttyname), or no prompt is read."""
    other = Pty()
    try:
        io_ = PhraseIO(stdin_fd=pty.slave, stderr=other.err, stderr_fd=other.slave)
        thread, out = ask_in_thread(pty, io_)
        thread.join(1)
        if thread.is_alive():  # it is reading: unblock it so the test fails instead of hanging
            pty.type(b"go live\n")
            thread.join(3)
        assert out == ["no_tty"]
        assert b"anything else rehearses" not in _drain(other.master)
    finally:
        other.close()
