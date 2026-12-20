"""F101 e2e_fake: `hc session` (run_session) with the real BrainServer, the e2e FakeSpawner/FakeChild, a
scripted FakeProvider and the test playing the menu-bar app (app channel socketpair + stop-line pipe).
Offline; nothing is posted (zero `act` on the wire in every case)."""

import asyncio
import os
from pathlib import Path
from typing import Any

import pytest

from e2e.app_side import AppSide, answering, spawner
from e2e.support import FakeSpawner, fixture, observation_for
from hc.cli import app_tasks, session_cmd
from hc.cli.session_cmd import EXIT_CHANNEL, run_session
from hc.providers.fake import FakeProvider, Text
from hc.safety import tickets
from hc.session import confirm_terminal

CANARY = "CANARY-f101-label"


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


def provider(steps: list[Any] | None = None) -> FakeProvider:
    return FakeProvider(steps or [Text('say "done"\n')])


async def started(side: AppSide, cfg: Any) -> asyncio.Task[int]:
    task = asyncio.get_running_loop().create_task(run_session(cfg))
    await side.until("state", phase="ready")
    return task


def types(spawn: FakeSpawner) -> list[str]:
    return [m["type"] for m in spawn.child.requests]


@pytest.mark.asyncio
async def test_ready_then_a_task_runs_through_the_one_body_and_returns_to_ready(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    side = AppSide()
    spawn = spawner()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, provider([Text("tap e1\n")]))
    try:
        task = await started(side, cfg)
        side.send("task", text="Add bread", app="com.apple.Notes")
        working = await side.until("state", phase="working")
        assert working["body"]["app"] == {"bundle_id": "com.apple.Notes", "name": "Notes"}
        assert working["body"]["mode"] == "rehearsal" and working["body"]["agent"]["id"] == "agt_cli"
        await side.until("state", phase="ready")
        assert "observe" in types(spawn) and "act" not in types(spawn)  # Rehearsal: zero act
        side.send("bye")
        assert (await side.until("ended"))["body"] == {"reason": "quit"}
        assert await asyncio.wait_for(task, 10) == 0
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_the_stop_line_goes_to_the_client_only_and_the_brain_never_reads_it(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    side = AppSide()
    spawn = spawner()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn)
    reads: list[int] = []
    real_read = os.read
    monkeypatch.setattr(os, "read", lambda fd, n: reads.append(fd) or real_read(fd, n))
    side.stop_byte()  # written before the brain even started: the brain must leave it for the client
    try:
        task = await started(side, cfg)
        child = spawn.child
        assert child.env["HC_APP_STOP_FD"] == str(side.stop_read)
        assert cfg.app_stop_fd is None  # the link closed the brain's copy right after the spawn (M15)
        with pytest.raises(BrokenPipeError):  # no read end is left in this process (the fake child has none)
            os.write(side.stop_write, b"s")
        assert side.stop_read not in reads  # M13: the brain never reads the stop line
        assert "HC_APP_FD" not in child.env  # the channel never reaches the client
        side.send("bye")
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_a_channel_stop_ends_the_tree_as_stopped(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    side = AppSide()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawner())
    try:
        task = await started(side, cfg)
        side.send("stop")
        assert (await side.until("ended"))["body"] == {"reason": "stopped"}
        assert await asyncio.wait_for(task, 10) == 15
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_the_clients_wire_stop_button_ends_the_tree_and_a_later_task_never_runs(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    side = AppSide()
    spawn = spawner()
    prov = provider()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, prov)
    try:
        task = await started(side, cfg)
        assert spawn.child.conn is not None
        await spawn.child.conn.send(fixture("stop--button"))
        side.send("task", text="Add bread", app="com.apple.Notes")  # M38: after the stop, never run
        assert (await side.until("ended"))["body"] == {"reason": "stopped"}
        assert await asyncio.wait_for(task, 10) == 15
        assert "observe" not in types(spawn) and prov.pulls == 0
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_eof_from_the_app_ends_the_tree_as_quit(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    side = AppSide()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawner())
    task = await started(side, cfg)
    side.close_app()  # the app crashed: EOF, never a bye (M39: EOF stops, not only the timer)
    assert await asyncio.wait_for(task, 10) == 0  # a normal close; the lifeline is only the backstop
    await side.close(cfg)


@pytest.mark.asyncio
@pytest.mark.parametrize("line", [b'{"v":1,"type":"stop","body":{"live":true}}\n', b"not json\n",
                                  b'{"v":2,"type":"bye","body":{}}\n'])  # fmt: skip
async def test_a_malformed_line_ends_the_tree_with_exit_4(
    short_tmp: Path, tmp_path: Path, client_bin: Path, line: bytes
) -> None:
    side = AppSide()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawner())
    try:
        task = await started(side, cfg)
        side.send_raw(line)
        assert (await side.until("ended"))["body"] == {"reason": "error"}
        assert await asyncio.wait_for(task, 10) == EXIT_CHANNEL
        assert session_cmd.CHANNEL_BAD in cfg.stderr.getvalue()  # type: ignore[attr-defined]
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_a_task_while_busy_replaces_it(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    """F185 (ADR 0051): a second task replaces the first; this client's hello lacks `task_cancelled`, so the
    hand-off fails closed and the tree ends stopped (the second never observes)."""
    side = AppSide()
    gate = asyncio.Event()

    async def slow(child: Any) -> int | None:
        conn = await child.connect()
        while True:
            message = await conn.recv(timeout=120)
            child.requests.append(message)
            if message["type"] == "observe":
                await gate.wait()
                await conn.send(observation_for(message, "observation"))

    spawn = FakeSpawner(slow)
    prov = provider([Text('say "one"\n')])
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, prov)
    try:
        task = await started(side, cfg)
        side.send("task", text="first", app="com.apple.Notes")
        await side.until("state", phase="working")
        side.send("task", text="second", app="com.apple.Notes")
        assert (await side.until("ended"))["body"]["reason"] == "stopped"
        await asyncio.wait_for(task, 10)
        assert types(spawn).count("observe") == 1
        assert app_tasks.REPLACED in cfg.stderr.getvalue()  # type: ignore[attr-defined]
    finally:
        gate.set()
        await side.close(cfg)


@pytest.mark.asyncio
@pytest.mark.parametrize("turn", ["tap e1\n", 'type "hello\\nworld" into e7\n', "keys cmd+backspace\n"])
async def test_confirm_class_work_is_never_approved_and_no_terminal_is_opened(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch, turn: str
) -> None:
    """I6: in an app tree nothing can approve. Rehearsal prints `would` outcomes only; the only source of a
    ConfirmedDecision (tickets.confirmed) is never reached and /dev/tty is never opened."""
    confirmed: list[Any] = []
    real = tickets.confirmed
    monkeypatch.setattr(tickets, "confirmed", lambda *a, **k: confirmed.append(1) or real(*a, **k))
    monkeypatch.setattr(confirm_terminal, "open_tty", lambda *a, **k: pytest.fail("opened /dev/tty"),
                        raising=False)  # fmt: skip
    side = AppSide()
    spawn = spawner()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, provider([Text(turn)]))
    try:
        task = await started(side, cfg)
        side.send("task", text=f"do it {CANARY}", app="com.apple.Notes")
        await side.until("state", phase="working")
        await side.until("state", phase="ready")
        side.send("bye")
        await asyncio.wait_for(task, 10)
        assert confirmed == [] and "act" not in types(spawn)
        assert CANARY not in cfg.stdout.getvalue() + cfg.stderr.getvalue()  # type: ignore[attr-defined]
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_run_text_never_reaches_the_app_channel(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    """S-14: planned events carry screen text; the app gets only state/ended snapshots."""
    side = AppSide()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawner(), provider([Text(f'say "{CANARY}"\n')]))
    seen: list[dict[str, Any]] = []
    try:
        task = await started(side, cfg)
        side.send("task", text="Add bread", app="com.apple.Notes")
        seen.append(await side.until("state", phase="working"))
        seen.append(await side.until("state", phase="ready"))
        side.send("bye")
        seen.append(await side.until("ended"))
        await asyncio.wait_for(task, 10)
        assert all(m["type"] in ("state", "ended") for m in seen)
        assert CANARY not in repr(seen) + cfg.stdout.getvalue()  # type: ignore[attr-defined]
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_an_unknown_host_refuses_before_anything_is_spawned(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    side = AppSide()
    spawn = spawner()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn)
    cfg.host = lambda: None
    try:
        code = await asyncio.wait_for(run_session(cfg), 10)
        assert code == 8 and spawn.children == []
        assert (await side.until("ended"))["body"] == {"reason": "error"}
    finally:
        await side.close(cfg)


def test_answering_is_the_shared_behaviour() -> None:
    assert spawner().behaviour is answering


@pytest.mark.asyncio
@pytest.mark.parametrize("order", ["task_then_bye", "bye_then_task"])
async def test_a_task_and_a_bye_in_one_read_never_runs_the_task(
    short_tmp: Path, tmp_path: Path, client_bin: Path, order: str
) -> None:
    side = AppSide()
    spawn = spawner()
    prov = provider()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, prov)
    try:
        task = await started(side, cfg)
        lines = [
            b'{"v":1,"type":"task","body":{"id":"tsk_0000000000000001","text":"Add bread",'
            b'"app":"com.apple.Notes"}}\n',
            b'{"v":1,"type":"bye","body":{}}\n',
        ]
        side.send_raw(b"".join(lines if order == "task_then_bye" else lines[::-1]))
        seen: list[dict[str, Any]] = []
        while (message := await side.recv())["type"] != "ended":
            seen.append(message)
        assert message["body"] == {"reason": "quit"}
        results = [m["body"] for m in seen if m["type"] == "result"]
        if order == "task_then_bye":  # F180: the queued task still gets its one result, before `ended`
            assert [(r["task"], r["outcome"]) for r in results] == [("tsk_0000000000000001", "stopped")]
        else:  # a task after the bye is never accepted: no result
            assert results == []
        assert await asyncio.wait_for(task, 10) == 0
        assert "observe" not in types(spawn) and prov.pulls == 0
    finally:
        await side.close(cfg)
