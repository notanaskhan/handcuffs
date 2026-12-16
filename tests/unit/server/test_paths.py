"""F020: run directory, socket path and stale-socket handling."""

import os
import socket
import stat
from pathlib import Path

import pytest

from hc.server.paths import RunDirError, clear_stale, prepare_run_dir, socket_path
from hc.server.peer import peer_uid
from hc.server.token import new_session_token, tokens_match


def mode(path: Path) -> int:
    return stat.S_IMODE(os.lstat(path).st_mode)


def test_new_dir_is_0700_and_parents_are_created(short_tmp: Path) -> None:
    run = prepare_run_dir(short_tmp / "a" / "run")
    assert mode(run) == 0o700


def test_loose_dir_is_tightened(short_tmp: Path) -> None:
    run = short_tmp / "run"
    run.mkdir(mode=0o755)
    os.chmod(run, 0o755)
    prepare_run_dir(run)
    assert mode(run) == 0o700


def test_dir_owned_by_someone_else_is_refused(short_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    uid = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: uid + 1)
    with pytest.raises(RunDirError):
        prepare_run_dir(short_tmp / "run")


def test_symlinked_or_file_run_dir_is_refused(short_tmp: Path) -> None:
    real = short_tmp / "real"
    real.mkdir(mode=0o700)
    (short_tmp / "link").symlink_to(real)
    with pytest.raises(RunDirError):
        prepare_run_dir(short_tmp / "link")
    (short_tmp / "file").write_text("x")
    with pytest.raises(RunDirError):
        prepare_run_dir(short_tmp / "file")


def test_long_socket_path_is_refused(short_tmp: Path) -> None:
    with pytest.raises(RunDirError):
        socket_path(short_tmp / ("d" * 100))


def test_regular_file_at_socket_path_is_left_alone(short_tmp: Path) -> None:
    target = short_tmp / "brain.sock"
    target.write_text("not a socket")
    with pytest.raises(RunDirError):
        clear_stale(target)
    assert target.read_text() == "not a socket"


def test_stale_socket_is_removed_but_a_live_one_is_not(short_tmp: Path) -> None:
    path = short_tmp / "brain.sock"
    live = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    live.bind(os.fspath(path))
    live.listen(1)
    try:
        with pytest.raises(RunDirError, match="already running"):
            clear_stale(path)
        assert path.exists()
    finally:
        live.close()
    clear_stale(path)  # nobody listening any more
    assert not path.exists()


def test_tokens() -> None:
    token = new_session_token()
    assert len(token) == 64 and token != new_session_token()
    assert tokens_match(token, token)
    assert not tokens_match(token, token.upper())
    assert not tokens_match(token, token[:-1] + "é")
    assert not tokens_match(token, None)


def test_peer_uid_on_a_real_connection() -> None:
    a, b = socket.socketpair(socket.AF_UNIX)
    try:
        assert peer_uid(a) == os.getuid()
    finally:
        a.close()
        b.close()


class FakeSock:
    def __init__(self, buf: object) -> None:
        self.buf = buf

    def getsockopt(self, *args: int) -> object:
        if isinstance(self.buf, Exception):
            raise self.buf
        return self.buf


@pytest.mark.parametrize(
    "buf", [b"", b"\x00" * 7, (1).to_bytes(4, "little") + b"\x00" * 72, OSError(), "str"]
)
def test_peer_uid_fails_closed_on_odd_buffers(buf: object) -> None:
    if os.uname().sysname != "Darwin" and isinstance(buf, bytes) and len(buf) > 12:
        pytest.skip("xucred version check is macOS-only")
    assert peer_uid(FakeSock(buf)) is None


class Saturated:
    """A socket whose connect times out (a live but busy brain)."""

    def __init__(self, *args: object) -> None:
        pass

    def settimeout(self, value: float) -> None:
        pass

    def connect(self, address: object) -> None:
        raise TimeoutError

    def close(self) -> None:
        pass


def test_unclear_probe_never_removes_the_socket(short_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import hc.server.paths as paths

    path = short_tmp / "brain.sock"
    live = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    live.bind(os.fspath(path))
    live.close()
    monkeypatch.setattr(paths.socket, "socket", Saturated)
    with pytest.raises(RunDirError):
        clear_stale(path)
    assert path.exists()
