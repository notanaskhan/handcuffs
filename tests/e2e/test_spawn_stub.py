"""F029 Rev 2 item 4: the real spawner, tested with an offline stub child (a tiny Python script run with this
interpreter, never hc-client). The stub reports what it inherited; the test checks the token arrived only
over the pipe, exactly 65 bytes then EOF, with no other pipe or socket inherited."""

import functools
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from hc import cli

TOKEN = "5a" * 32
STUB = """
import json, os, stat, sys
fds = []
token_fd = int(os.environ["HC_SESSION_TOKEN_FD"])
# Past the token's fd too: under an xdist worker with many open files the pipe can land above 255.
for fd in range(max(256, token_fd + 64)):
    try:
        mode = os.fstat(fd).st_mode
    except OSError:
        continue
    fds.append([fd, stat.S_ISSOCK(mode), stat.S_ISFIFO(mode)])
data = b""
while True:
    chunk = os.read(token_fd, 1024)
    if not chunk:
        break
    data += chunk
json.dump({"fds": fds, "token_fd": token_fd, "data": data.decode(), "env": dict(os.environ),
           "argv": sys.argv, "ppid": os.getppid()}, sys.stdout)
"""


@pytest.fixture
def stub(tmp_path: Path) -> Path:
    path = tmp_path / "stub-client"
    path.write_text(f"#!{sys.executable}\n{STUB}")
    path.chmod(0o755)
    return path


def run_stub(stub: Path, short_tmp: Path, tmp_path: Path, env: dict[str, str]) -> dict[str, Any]:
    listener = socket.socket(
        socket.AF_UNIX, socket.SOCK_STREAM
    )  # a listener held by this (the brain) process
    listener.bind(str(short_tmp / "brain.sock"))
    listener.listen()
    out = tmp_path / "report.json"
    try:
        with out.open("w") as sink:
            spawn = functools.partial(cli.spawn_client, stdout=sink)
            child = cli.start_client(stub, TOKEN, short_tmp / "brain.sock", spawn, env)
            assert child.wait(timeout=20) == 0
    finally:
        listener.close()
    report: dict[str, Any] = json.loads(out.read_text())
    return report


def test_token_only_on_the_pipe_and_nothing_else_inherited(
    stub: Path, short_tmp: Path, tmp_path: Path
) -> None:
    env = {"HOME": str(tmp_path), "OPENAI_API_KEY": "sk-test-000000000000000000000000", "PATH": "/usr/bin"}
    report = run_stub(stub, short_tmp, tmp_path, env)
    assert report["data"] == TOKEN + "\n"  # exactly 65 bytes, then EOF: no write end is open anywhere
    assert TOKEN not in json.dumps(report["env"]) and TOKEN not in json.dumps(report["argv"])
    # The child's own runtime adds two locale keys at startup (CoreFoundation and Python's C-locale coercion).
    added_by_child = {"__CF_USER_TEXT_ENCODING", "LC_CTYPE"}
    assert set(report["env"]) - added_by_child == {"HOME", "HC_SESSION_TOKEN_FD", "HC_SOCKET"}
    assert report["env"]["HC_SOCKET"] == str(short_tmp / "brain.sock")
    # Beyond stdin/stdout/stderr (whatever the test runner made them) only the token's read end is open.
    fds = {fd: (sock, fifo) for fd, sock, fifo in report["fds"] if fd > 2}
    assert not any(sock for sock, _ in fds.values()), "the listener socket must not be inherited"
    assert fds == {report["token_fd"]: (False, True)} and report["token_fd"] >= 3
    assert report["argv"] == [str(stub)]
    assert report["ppid"] == os.getpid()


def test_spawn_execs_an_absolute_path_without_a_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[Any, dict[str, Any]]] = []

    class Popen:
        def __init__(self, args: Any, **kw: Any) -> None:
            seen.append((args, kw))

    monkeypatch.setattr(cli.spawn.subprocess, "Popen", Popen)  # F030: spawning moved to cli/spawn.py
    cli.spawn_client(Path("/opt/hc/hc-client"), {"HC_SESSION_TOKEN_FD": "9"}, 9)
    ((args, kw),) = seen
    assert args == ["/opt/hc/hc-client"]
    assert kw["shell"] is False and kw["close_fds"] is True and kw["pass_fds"] == (9,)
    assert kw["env"] == {"HC_SESSION_TOKEN_FD": "9"} and kw["stdin"] == subprocess.DEVNULL
    assert "preexec_fn" not in kw and "executable" not in kw
    with pytest.raises(ValueError):
        cli.spawn_client(Path("hc-client"), {}, 9)


def test_client_env_keeps_only_what_the_client_needs() -> None:
    base = {"HOME": "/h", "TMPDIR": "/t", "LANG": "en", "PATH": "/bin", "HC_SESSION_TOKEN": "x" * 64}
    base |= {"HC_OPENAI_KEY": "sk-1", "DYLD_INSERT_LIBRARIES": "/evil.dylib", "HC_SESSION_TOKEN_FD": "1"}
    env = cli.client_env(7, Path("/run/brain.sock"), base)
    assert env == {"HOME": "/h", "TMPDIR": "/t", "LANG": "en", "HC_SESSION_TOKEN_FD": "7",
                   "HC_SOCKET": "/run/brain.sock"}  # fmt: skip


def test_client_path_is_absolute_and_never_from_path(tmp_path: Path) -> None:
    built = tmp_path / "debug" / "hc-client"
    built.parent.mkdir()
    built.write_text("")
    on_path = tmp_path / "bin"
    on_path.mkdir()
    (on_path / "hc-client").write_text("")
    assert cli.client_path({"HC_CLIENT_PATH": "/abs/hc-client"}, ()) == Path("/abs/hc-client")
    assert cli.client_path({"HC_CLIENT_PATH": "rel/hc-client"}, (built,)) is None
    assert cli.client_path({"PATH": str(on_path)}, (tmp_path / "missing", built)) == built
    assert cli.client_path({"PATH": str(on_path)}, ()) is None
    assert all(p.is_absolute() and p.name == "hc-client" for p in cli.CLIENT_CANDIDATES)


def test_start_client_closes_both_pipe_ends_in_the_parent(tmp_path: Path) -> None:
    got: list[int] = []

    def spawn(path: Path, env: dict[str, str], token_fd: int) -> object:
        got.append(token_fd)
        assert os.read(token_fd, 100) == (TOKEN + "\n").encode()
        assert os.read(token_fd, 100) == b""  # EOF: the parent's write end is already closed
        return object()

    cli.start_client(Path("/abs/hc-client"), TOKEN, tmp_path / "s.sock", spawn, {})
    with pytest.raises(OSError):
        os.fstat(got[0])
