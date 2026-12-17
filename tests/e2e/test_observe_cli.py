"""F029 e2e_fake: `hc observe --app` with the real BrainServer, a fake spawner and an in-process FakeClient.

Offline: the "child" is an asyncio task speaking the wire over the real Unix socket (docs/sprints/F029.md).
"""

import asyncio
import io
import json
import os
import signal
import socket
import stat
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from e2e.support import (
    TAG,
    FakeChild,
    FakeSpawner,
    after_observe,
    disconnect_after_observe,
    exit_with,
    forever,
    golden,
    observation_for,
    reply,
    silent,
)
from hc.cli import ObserveConfig, run_observe
from hc.cli.spawn import CLOSE_GRACE_S
from hc.core.clock import FakeClock
from hc.session import observe_text as text

SECRET_ENV = {"HOME": "/Users/nobody", "OPENAI_API_KEY": "sk-test-not-a-real-key-000000000000",
              "HC_ANTHROPIC_KEY": "sk-ant-test-0000000000000000000000", "PATH": "/usr/bin:/bin"}  # fmt: skip


@dataclass
class Run:
    code: int
    out: str
    err: str
    spawner: FakeSpawner
    cfg: ObserveConfig


@pytest.fixture
def client_bin(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    yield path


def config(short_tmp: Path, tmp_path: Path, spawner: FakeSpawner, client: Path | None,
           **kw: object) -> ObserveConfig:  # fmt: skip
    values: dict[str, object] = {
        "run_dir": short_tmp / "run", "timing_dir": tmp_path / "logs", "client": client, "spawn": spawner,
        "clock": FakeClock(), "tag": TAG, "base_env": SECRET_ENV, "stdout": io.StringIO(),
        "stderr": io.StringIO(), "hello_timeout_s": 2.0, "reply_grace_s": 1.0,
    }  # fmt: skip
    values.update(kw)
    return ObserveConfig(**values)  # type: ignore[arg-type]


async def observe(app: str, short_tmp: Path, tmp_path: Path, behaviour: object, client: Path | None,
                  **kw: object) -> Run:  # fmt: skip
    spawner = FakeSpawner(behaviour)  # type: ignore[arg-type]
    cfg = config(short_tmp, tmp_path, spawner, client, **kw)
    code = await asyncio.wait_for(run_observe(app, cfg), 15)
    await asyncio.sleep(0)  # the fake child (in this process) closes its socket on the next loop pass
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    return Run(code, out, err, spawner, cfg)


def cleaned_up(run: Run) -> None:
    """The child was killed and reaped, and the socket and run dir are gone."""
    for child in run.spawner.children:
        assert child.returncode is not None
    assert not (run.cfg.run_dir / "brain.sock").exists()
    assert not run.cfg.run_dir.exists()


def spans(tmp_path: Path) -> list[dict[str, object]]:
    path = tmp_path / "logs" / "timing-20260101.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


# --- success --------------------------------------------------------------------------------------------


GOLDEN_CASES = [("observation", "Notes"), ("observation--secure-rows", "fixtureapp"),
                ("observation--partial", "com.apple.Notes")]  # fmt: skip


@pytest.mark.asyncio
@pytest.mark.parametrize(("fixture", "app"), GOLDEN_CASES)
async def test_prints_the_golden_table_and_exits_0(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                                   fixture: str, app: str) -> None:  # fmt: skip
    run = await observe(app, short_tmp, tmp_path, reply(fixture), client_bin)
    assert (run.code, run.err) == (0, "")
    assert run.out == golden(fixture)
    cleaned_up(run)


@pytest.mark.asyncio
async def test_sends_one_observe_for_the_bundle_with_null_pid(short_tmp: Path, tmp_path: Path,
                                                              client_bin: Path) -> None:  # fmt: skip
    run = await observe("Notes", short_tmp, tmp_path, reply("observation"), client_bin)
    (request,) = run.spawner.child.requests
    assert request["type"] == "observe"
    assert request["agent"] == "agt_cli"
    assert request["body"] == {"app": {"bundle_id": "com.apple.Notes", "pid": None}, "budget_ms": 250,
                               "find": None, "private_app": None, "step": False}  # fmt: skip


@pytest.mark.asyncio
async def test_timing_log_has_observe_and_transport_spans(short_tmp: Path, tmp_path: Path,
                                                          client_bin: Path) -> None:  # fmt: skip
    await observe("Notes", short_tmp, tmp_path, reply("observation"), client_bin)
    got = {s["span"]: s for s in spans(tmp_path)}
    assert {"observe", "transport"} <= set(got)
    assert got["observe"]["agent"] == got["transport"]["agent"] == "agt_cli"
    assert got["observe"]["app"] == "com.apple.Notes"
    assert got["observe"]["outcome"] == got["transport"]["outcome"] == "ok"


@pytest.mark.asyncio
async def test_token_travels_only_through_the_pipe(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    run = await observe("Notes", short_tmp, tmp_path, reply("observation"), client_bin)
    child = run.spawner.child
    assert len(child.token_bytes) == 65 and child.token_bytes.endswith(b"\n")
    assert child.token_eof, "the parent's write end must be closed before the child reads"
    assert child.token not in json.dumps(child.env) and child.token not in str(child.path)
    assert child.path == client_bin and child.path.is_absolute()
    assert child.env["HC_SESSION_TOKEN_FD"] == str(child.token_fd) and child.token_fd >= 3
    assert child.env["HC_SOCKET"] == str(run.cfg.run_dir / "brain.sock")
    assert set(child.env) <= {
        "HOME",
        "TMPDIR",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "HC_SESSION_TOKEN_FD",
        "HC_SOCKET",
    }
    with pytest.raises(OSError):
        os.fstat(child.token_fd)  # the parent closed its copy of the read end after the spawn
    assert child.token not in run.out + run.err


@pytest.mark.asyncio
async def test_socket_is_private_while_running(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    modes: list[int] = []

    def look() -> None:
        modes.append(stat.S_IMODE(os.lstat(short_tmp / "run" / "brain.sock").st_mode))
        modes.append(stat.S_IMODE(os.lstat(short_tmp / "run").st_mode))

    run = await observe("Notes", short_tmp, tmp_path, after_observe(look), client_bin, reply_grace_s=0.1)
    assert modes == [0o600, 0o700]
    assert run.code == text.EXIT_NO_OBSERVATION


# --- accessibility, reach and names ---------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("after", ["start", "hello", "observe"])
async def test_client_exit_3_prints_the_grant_message_and_exits_3(
    short_tmp: Path, tmp_path: Path, client_bin: Path, after: str
) -> None:
    run = await observe("Notes", short_tmp, tmp_path, exit_with(3, after), client_bin)
    assert (run.code, run.out) == (3, "")
    assert run.err == text.GRANT_ACCESSIBILITY + "\n"
    assert "System Settings" in run.err and "Accessibility" in run.err
    cleaned_up(run)


@pytest.mark.asyncio
async def test_not_running_exits_4_with_its_line(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    run = await observe("notes", short_tmp, tmp_path, reply("observation--not-running"), client_bin)
    assert (run.code, run.out, run.err) == (4, "", "Notes is not running.\n")
    cleaned_up(run)


@pytest.mark.asyncio
async def test_null_pid_off_space_prints_only_the_neutral_line(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    app = {"bundle_id": "com.apple.Notes", "name": "Notes", "pid": None}
    run = await observe("Notes", short_tmp, tmp_path, reply("observation--off-space", app=app), client_bin)
    assert run.code == 4
    assert run.err == text.reach_line("off_space", "Notes") + "\n"


@pytest.mark.asyncio
async def test_unknown_app_exits_2_without_spawning_and_echoes_escaped(short_tmp: Path, tmp_path: Path,
                                                                      client_bin: Path) -> None:  # fmt: skip
    run = await observe("Not\x1b]0;pwn\x07pad", short_tmp, tmp_path, reply("observation"), client_bin)
    assert run.code == 2 and run.out == ""
    assert "\x1b" not in run.err and "\x07" not in run.err and "\\u001b" in run.err
    assert run.spawner.children == []
    assert not (short_tmp / "run").exists()


# --- failures: each has a fixed message, an exit code, and full cleanup ---------------------------------


@pytest.mark.asyncio
async def test_missing_binary_exits_5(short_tmp: Path, tmp_path: Path) -> None:
    for client in (None, tmp_path / "nope" / "hc-client"):
        run = await observe("Notes", short_tmp, tmp_path, reply("observation"), client)
        assert (run.code, run.out, run.err) == (5, "", text.CLIENT_MISSING + "\n")
        assert run.spawner.children == []
        cleaned_up(run)


@pytest.mark.asyncio
async def test_child_exiting_before_hello_exits_5(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    run = await observe("Notes", short_tmp, tmp_path, exit_with(1), client_bin)
    assert (run.code, run.out, run.err) == (5, "", text.CLIENT_EXITED + "\n")
    cleaned_up(run)


@pytest.mark.timing
@pytest.mark.asyncio
async def test_no_hello_in_time_exits_5(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    started = time.monotonic()
    run = await observe("Notes", short_tmp, tmp_path, silent(connect=False), client_bin, hello_timeout_s=0.3)
    assert (run.code, run.out, run.err) == (5, "", text.NO_HELLO + "\n")
    assert time.monotonic() - started < 3
    assert run.spawner.child.signals[0] == "TERM"
    cleaned_up(run)


@pytest.mark.asyncio
async def test_hello_timeout_default_is_5_seconds() -> None:
    assert ObserveConfig(run_dir=Path("/x")).hello_timeout_s == 5.0
    assert ObserveConfig(run_dir=Path("/x")).reply_grace_s == 2.0


@pytest.mark.asyncio
async def test_no_observation_in_time_exits_6(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    run = await observe("Notes", short_tmp, tmp_path, silent(), client_bin, reply_grace_s=0.2)
    assert (run.code, run.out, run.err) == (6, "", text.NO_OBSERVATION + "\n")
    assert [s["outcome"] for s in spans(tmp_path) if s["span"] == "observe"] == ["timeout"]
    cleaned_up(run)


WRONG = [{"agent": "agt_other"}, {"app": {"bundle_id": "com.apple.Safari", "name": "Notes", "pid": 7}}]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", WRONG)
async def test_wrong_agent_or_app_is_discarded_then_times_out(
    short_tmp: Path, tmp_path: Path, client_bin: Path, change: dict[str, object]
) -> None:
    agent = change.pop("agent", None)
    behaviour = reply("observation", agent=agent, **change)  # type: ignore[arg-type]
    run = await observe("Notes", short_tmp, tmp_path, behaviour, client_bin, reply_grace_s=0.2)
    assert (run.code, run.out, run.err) == (6, "", text.NO_OBSERVATION + "\n")


@pytest.mark.timing
@pytest.mark.asyncio
async def test_disconnect_while_waiting_exits_6_promptly(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    started = time.monotonic()
    run = await observe(
        "Notes", short_tmp, tmp_path, disconnect_after_observe(), client_bin, reply_grace_s=5.0
    )
    assert (run.code, run.out, run.err) == (6, "", text.DISCONNECTED + "\n")
    assert time.monotonic() - started < 4
    cleaned_up(run)


@pytest.mark.asyncio
@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
async def test_signal_exits_130_after_cleanup(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                              sig: signal.Signals) -> None:  # fmt: skip
    handled = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    # A stand-in handler, so a signal the CLI fails to handle can't kill the test runner itself.
    original = signal.signal(sig, lambda *_: None)
    try:
        before = [signal.getsignal(s) for s in handled]
        behaviour = after_observe(lambda: os.kill(os.getpid(), sig))
        run = await observe("Notes", short_tmp, tmp_path, behaviour, client_bin, reply_grace_s=2.0)
        after = [signal.getsignal(s) for s in handled]
    finally:
        signal.signal(sig, original)
    assert (run.code, run.out, run.err) == (130, "", text.INTERRUPTED + "\n")
    # Batch A: the session is closed first and the connected client leaves on EOF, so no SIGTERM is needed.
    assert (run.spawner.child.signals, run.spawner.child.returncode) == ([], 0)
    cleaned_up(run)
    assert after == before


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupt", [False, True])
async def test_a_client_that_ignores_eof_still_gets_sigterm(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                                           interrupt: bool) -> None:  # fmt: skip
    """SIGTERM stays the fallback (batch A): a connected client still running CLOSE_GRACE_S after the session
    closed is terminated, at a normal end and on Ctrl-C."""
    original = signal.signal(signal.SIGINT, lambda *_: None)

    async def stubborn(child: FakeChild) -> int | None:
        child.leaves_on_eof = False
        request = await child.observe_request()
        assert child.conn is not None
        if interrupt:
            os.kill(os.getpid(), signal.SIGINT)
        else:
            await child.conn.send(observation_for(request, "observation"))
        await forever()
        return None

    try:
        started = time.monotonic()
        run = await observe("Notes", short_tmp, tmp_path, stubborn, client_bin, reply_grace_s=2.0)
        took = time.monotonic() - started
    finally:
        signal.signal(signal.SIGINT, original)
    assert run.code == (130 if interrupt else 0)
    assert run.spawner.child.signals == ["TERM"]
    assert took >= CLOSE_GRACE_S
    cleaned_up(run)


@pytest.mark.asyncio
async def test_another_brain_running_exits_7_and_touches_nothing(short_tmp: Path, tmp_path: Path,
                                                                 client_bin: Path) -> None:  # fmt: skip
    run_dir = short_tmp / "run"
    run_dir.mkdir(mode=0o700)
    other = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        other.bind(str(run_dir / "brain.sock"))
        other.listen()
        run = await observe("Notes", short_tmp, tmp_path, reply("observation"), client_bin)
        assert (run.code, run.out, run.err) == (7, "", text.BRAIN_RUNNING + "\n")
        assert run.spawner.children == []
        assert (run_dir / "brain.sock").exists()
    finally:
        other.close()


# --- security review LOWs: client binary trust, no secrets in repr ---------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("target", "mode"), [("file", 0o775), ("file", 0o757), ("dir", 0o775), ("dir", 0o777)]
)
async def test_group_or_world_writable_client_is_refused_with_exit_5(
    short_tmp: Path, tmp_path: Path, client_bin: Path, target: str, mode: int
) -> None:
    (client_bin if target == "file" else client_bin.parent).chmod(mode)
    try:
        run = await observe("Notes", short_tmp, tmp_path, reply("observation"), client_bin)
    finally:
        client_bin.parent.chmod(0o755)
    assert (run.code, run.out, run.err) == (5, "", text.CLIENT_UNTRUSTED + "\n")
    assert run.spawner.children == []
    cleaned_up(run)


@pytest.mark.asyncio
async def test_client_owned_by_someone_else_is_refused(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: real + 1)
    from hc import cli

    assert not cli.trusted_client(client_bin)
    monkeypatch.setattr(os, "getuid", lambda: real)
    assert cli.trusted_client(client_bin)


def test_config_repr_hides_the_base_environment() -> None:
    cfg = ObserveConfig(run_dir=Path("/x"), base_env=SECRET_ENV)
    shown = repr(cfg)
    assert "_KEY" not in shown and "sk-" not in shown
