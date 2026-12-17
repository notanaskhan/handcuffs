"""F007: tests are offline. The guard is active for this whole session via `-p offline_guard`."""

import asyncio
import os
import socket
import tempfile
import textwrap
from pathlib import Path

import pytest

from offline_guard import MESSAGE, OfflineError, allowed_unix_path

ROOT = Path(__file__).parents[2]


@pytest.mark.parametrize(
    "attempt",
    [
        lambda: socket.socket().connect(("127.0.0.1", 9)),
        lambda: socket.socket().connect_ex(("127.0.0.1", 9)),
        lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("127.0.0.1", 9)),
        lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendmsg([b"x"], [], 0, ("127.0.0.1", 9)),
        lambda: socket.getaddrinfo("example.com", 80),
        lambda: socket.gethostbyname("example.com"),
        lambda: socket.gethostbyname_ex("example.com"),
        lambda: socket.gethostbyaddr("93.184.216.34"),
        lambda: socket.getnameinfo(("93.184.216.34", 80), 0),
        lambda: socket.getfqdn("example.com"),
        lambda: socket.create_connection(("127.0.0.1", 9)),
        lambda: asyncio.run(asyncio.open_connection("127.0.0.1", 9)),
    ],
    ids=["connect", "connect_ex", "udp_sendto", "udp_sendmsg", "getaddrinfo", "gethostbyname",
         "gethostbyname_ex", "gethostbyaddr", "getnameinfo", "getfqdn",
         "create_connection", "asyncio_open_connection"],
)  # fmt: skip
def test_network_attempts_raise_offline_error(attempt: object) -> None:
    with pytest.raises(OfflineError, match=MESSAGE):
        attempt()  # type: ignore[operator]


def test_unix_socket_echo_under_short_tmp(short_tmp: Path) -> None:
    path = str(short_tmp / "s")
    assert len(path.encode()) < 104
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(path)
        server.listen(1)
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(path)
            conn, _ = server.accept()
            with conn:
                client.sendall(b"h")
                conn.sendall(conn.recv(1))
                assert client.recv(1) == b"h"


def test_socketpair_still_works() -> None:
    a, b = socket.socketpair()
    with a, b:
        a.sendall(b"x")
        assert b.recv(1) == b"x"


def test_unix_path_outside_temp_is_refused() -> None:
    with socket.socket(socket.AF_UNIX) as sock, pytest.raises(OfflineError, match=MESSAGE):
        sock.connect("/usr/hc-not-allowed")


def test_allowed_unix_path_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tmp = Path(tempfile.gettempdir())
    assert allowed_unix_path(tmp_path / "s")
    assert allowed_unix_path(str(tmp_path / "s").encode())
    assert allowed_unix_path(os.path.realpath(tmp_path) + "/s")  # /private/var form
    assert allowed_unix_path(str(tmp_path).replace("/private/var/", "/var/", 1) + "/s")  # /var symlink form
    assert not allowed_unix_path(str(tmp / ".." / ".." / "s"))
    assert not allowed_unix_path(str(tmp).rstrip("/") + "foo/s")
    assert not allowed_unix_path("/usr/s")
    assert not allowed_unix_path("\0abstract")
    assert not allowed_unix_path("")
    assert not allowed_unix_path(("127.0.0.1", 9))
    monkeypatch.chdir(tmp_path)
    assert allowed_unix_path("relative.sock")
    monkeypatch.chdir("/")
    assert not allowed_unix_path("relative.sock")


def _inner(pytester: pytest.Pytester, source: str, *extra: str) -> pytest.RunResult:
    pytester.makepyfile(test_inner=textwrap.dedent(source))
    args = ["-c", str(ROOT / "pyproject.toml"), "--rootdir", str(ROOT), "-p", "no:cacheprovider", *extra]
    return pytester.runpytest_subprocess(*args, str(pytester.path / "test_inner.py"))


def test_real_wiring_blocks_tcp_in_a_fresh_session(pytester: pytest.Pytester) -> None:
    result = _inner(pytester, """
        import socket
        def test_tcp():
            socket.socket().connect(("127.0.0.1", 9))
    """)  # fmt: skip
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*OfflineError*", f"*{MESSAGE}*"])


def test_real_wiring_covers_import_time(pytester: pytest.Pytester) -> None:
    result = _inner(pytester, """
        import socket
        socket.socket().connect(("127.0.0.1", 9))
        def test_never_runs():
            pass
    """)  # fmt: skip
    assert result.ret != 0
    result.stdout.fnmatch_lines([f"*{MESSAGE}*"])


def test_negative_control_without_the_plugin_socket_is_unpatched(pytester: pytest.Pytester) -> None:
    source = """
        import _socket, socket
        def test_unpatched():
            assert socket.socket.connect is _socket.socket.connect
    """
    _inner(pytester, source, "-p", "no:offline_guard").assert_outcomes(passed=1)
    _inner(pytester, source).assert_outcomes(failed=1)


def test_every_xdist_worker_has_the_guard(pytester: pytest.Pytester) -> None:
    """ADR 0029: `make test` runs on pytest-xdist workers. `--dist each` sends the test to every worker, so
    each of the two workers must report the guard installed before collection and refusing TCP."""
    result = _inner(pytester, """
        import os, socket
        import pytest
        import offline_guard
        def test_guard_in_this_worker():
            print("guarded worker", os.environ["PYTEST_XDIST_WORKER"])
            assert offline_guard.active()
            with pytest.raises(offline_guard.OfflineError):
                socket.socket().connect(("127.0.0.1", 9))
    """, "-n", "2", "--dist", "each", "-rP")  # fmt: skip
    result.assert_outcomes(passed=2)
    result.stdout.fnmatch_lines_random(["*guarded worker gw0*", "*guarded worker gw1*"])


def test_xdist_workers_cover_import_time(pytester: pytest.Pytester) -> None:
    result = _inner(pytester, """
        import socket
        socket.socket().connect(("127.0.0.1", 9))
        def test_never_runs():
            pass
    """, "-n", "2")  # fmt: skip
    assert result.ret != 0
    result.stdout.fnmatch_lines([f"*{MESSAGE}*"])
