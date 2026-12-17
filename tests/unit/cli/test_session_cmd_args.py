"""F101 `hc session` start-up: no arguments, strict descriptor checks, both variables popped, fds made
non-inheritable (Rev 2 R5), equal fds refused (M33), a writable stop line refused (M40)."""

import contextlib
import os
import socket
from collections.abc import Iterator

import pytest

from hc import cli
from hc.cli import session_cmd
from hc.cli.session_cmd import NEEDS_APP, STOP_LINE_BAD, take_fds


@pytest.fixture
def fds() -> Iterator[tuple[int, int, int]]:
    """(brain's channel end, stop read end, stop write end); everything closed afterwards."""
    app, peer = socket.socketpair()
    read, write = os.pipe()
    os.set_inheritable(app.fileno(), True)
    os.set_inheritable(read, True)
    yield app.fileno(), read, write
    for fd in (read, write):
        with contextlib.suppress(OSError):
            os.close(fd)
    app.close()
    peer.close()


def env(app: object, stop: object) -> dict[str, str]:
    return {"HC_APP_FD": str(app), "HC_APP_STOP_FD": str(stop), "HOME": "/x"}


def test_any_argument_is_usage(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["session", "--live"]) == 2
    assert cli.main(["session", "task"]) == 2
    assert "takes no arguments" in capsys.readouterr().err


def test_valid_fds_are_taken_popped_and_made_non_inheritable(fds: tuple[int, int, int]) -> None:
    app, read, _ = fds
    environ = env(app, read)
    assert take_fds(environ) == (app, read)
    assert environ == {"HOME": "/x"}
    assert not os.get_inheritable(app) and not os.get_inheritable(read)


@pytest.mark.parametrize("app", [None, "", "abc", "-3", "2", "03x", "9999999", " 5"])
def test_bad_app_fd_needs_the_app(app: str | None, fds: tuple[int, int, int]) -> None:
    environ = env(app, fds[1]) if app is not None else {"HC_APP_STOP_FD": str(fds[1])}
    assert take_fds(environ) == NEEDS_APP
    assert "HC_APP_FD" not in environ and "HC_APP_STOP_FD" not in environ


def test_app_fd_that_is_not_a_socket(fds: tuple[int, int, int]) -> None:
    assert take_fds(env(fds[1], fds[1])) == NEEDS_APP


def test_equal_fds_are_refused(fds: tuple[int, int, int]) -> None:
    assert take_fds(env(fds[0], fds[0])) == STOP_LINE_BAD


def test_stop_line_must_be_a_read_only_fifo(fds: tuple[int, int, int], tmp_path: object) -> None:
    app, _, write = fds
    assert take_fds(env(app, write)) == STOP_LINE_BAD  # the write end (O_WRONLY)
    fifo = os.path.join(str(tmp_path), "fifo")
    os.mkfifo(fifo)
    rdwr = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    try:
        assert take_fds(env(app, rdwr)) == STOP_LINE_BAD  # M40: O_RDWR
    finally:
        os.close(rdwr)
    plain = os.open(str(tmp_path), os.O_RDONLY)
    try:
        assert take_fds(env(app, plain)) == STOP_LINE_BAD  # a directory, not a FIFO
    finally:
        os.close(plain)
    assert take_fds(env(app, 999)) == STOP_LINE_BAD  # not open


def test_session_main_refuses_without_the_app(monkeypatch: pytest.MonkeyPatch,
                                              capsys: pytest.CaptureFixture[str]) -> None:  # fmt: skip
    monkeypatch.delenv("HC_APP_FD", raising=False)
    monkeypatch.delenv("HC_APP_STOP_FD", raising=False)
    assert session_cmd.session_main([]) == 2
    assert capsys.readouterr().err.strip() == NEEDS_APP


def test_version_lists_session(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--version"]) == 0
    assert "session" in capsys.readouterr().out
