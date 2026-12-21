"""F180 e2e_fake: `hc session` with the real BrainServer, the e2e FakeSpawner/FakeChild and a scripted
FakeProvider; the test plays the menu-bar app. A bar task gets its progress lines, then exactly one result,
then `state{ready}`; stops, busy tasks, unknown apps, lost clients and give-up/ask plans each get their fixed
result. Labels follow ADR 0036 (own label only; never near, never a secure field's). Nothing is posted."""

import asyncio
import contextlib
import copy
from pathlib import Path
from typing import Any

import pytest

from e2e.app_side import AppSide, spawner, task_id
from e2e.support import FakeSpawner, fixture, observation_for
from hc.cli import app_turn
from hc.cli.session_cmd import run_session
from hc.providers.fake import FakeProvider, Stall, Text
from hc.safety.gate import Gate


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


async def started(side: AppSide, cfg: Any) -> asyncio.Task[int]:
    task = asyncio.get_running_loop().create_task(run_session(cfg))
    await side.until("state", phase="ready")
    return task


async def task_messages(side: AppSide, tid: str) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
    """Everything up to and including this task's result: (progress bodies, result body, message order)."""
    progress: list[dict[str, Any]] = []
    order: list[str] = []
    while True:
        message = await side.recv()
        order.append(message["type"])
        if message["type"] == "progress" and message["body"]["task"] == tid:
            progress.append(message["body"])
        elif message["type"] == "result" and message["body"]["task"] == tid:
            return progress, message["body"], order


def types(spawn: FakeSpawner) -> list[str]:
    return [m["type"] for m in spawn.child.requests]


Bodies = tuple[list[dict[str, Any]], dict[str, Any]]


async def run_one_task(side: AppSide, cfg: Any, spawn: FakeSpawner) -> Bodies:
    task = await started(side, cfg)
    side.send("task", text="Add bread", app="com.apple.Notes")
    progress, result, order = await task_messages(side, task_id(1))
    assert order.index("result") < len(order)  # the result is the last of this task's messages
    assert (await side.until("state"))["body"]["phase"] == "ready"  # the `ready` after the result
    side.send("bye")
    await asyncio.wait_for(task, 10)
    assert "act" not in types(spawn)  # Rehearsal: zero act
    return progress, result


@pytest.mark.asyncio
async def test_a_plan_gives_progress_in_order_then_one_result_then_ready(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    side = AppSide()
    spawn = spawner()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn,
                      FakeProvider([Text("tap e1\n"), Text('look\n'), Text('done "ok"\n')]))  # fmt: skip
    try:
        progress, result = await run_one_task(side, cfg, spawn)
        assert [(p["step"], p["verb"], p["kind"], p["label"]) for p in progress] == [
            (1, "tap", "would_do", "New Note"), (2, "look", "would_do", None)]  # fmt: skip
        assert all(p["agent"] == "agt_cli" and p["app"] == "com.apple.Notes" for p in progress)
        got = (result["outcome"], result["reason"], result["planned"], result["denied"])
        assert got == ("done", None, 1, 0)
        assert result["agent"] == "agt_cli"
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_every_bar_step_has_a_gate_decision_and_nothing_is_posted(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test step 10 (F048): a bar task is the planner path; each progress line is a gate decision."""
    decided: list[Any] = []
    real = Gate.decide

    async def decide(self: Gate, action: Any, ctx: Any) -> Any:
        decided.append(action)
        return await real(self, action, ctx)

    monkeypatch.setattr(Gate, "decide", decide)
    side = AppSide()
    spawn = spawner()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn,
                      FakeProvider([Text('tap e1\nput e7 "x" at end\nlook\n')]))  # fmt: skip
    try:
        progress, _ = await run_one_task(side, cfg, spawn)
        assert len(progress) == 3 and len(decided) == 3  # zero act asserted in run_one_task
        assert [a.agent.id for a in decided] == ["agt_cli"] * 3
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("plan", "expected"),
    [('fail "no such list"\n', ("failed", "gave_up")),
     ('ask "Which list?"\n', ("cancelled", "needs_answer")),
     ('say "hello"\n', ("failed", "nothing_planned")),
     ('tap e1\nfail "stuck"\n', ("failed", "gave_up"))],
)  # fmt: skip
async def test_fail_ask_and_say_only_plans_never_read_as_done(
    short_tmp: Path, tmp_path: Path, client_bin: Path, plan: str, expected: tuple[str, str]
) -> None:  # M29
    side = AppSide()
    spawn = spawner()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, FakeProvider([Text(plan)]))
    try:
        _, result = await run_one_task(side, cfg, spawn)
        assert (result["outcome"], result["reason"]) == expected
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_labels_follow_the_rules(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    """e1 has a label; e7 has only `near` text and a value; e19 is a secure field with a label."""
    side = AppSide()
    spawn = spawner()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn,
                      FakeProvider([Text('tap e1\ntap e7\nput e19 "pw-CANARY" at end\n')]))  # fmt: skip
    try:
        progress, _ = await run_one_task(side, cfg, spawn)
        by_step = {p["step"]: p for p in progress}
        assert by_step[1]["label"] == "New Note"
        assert by_step[2]["label"] is None  # never `near` ("Shopping") or the value
        assert by_step[3]["label"] is None  # a secure field's label is withheld
        assert "Shopping" not in repr(progress) and "pw-CANARY" not in repr(progress)
        assert "handcuffs-spike note" not in repr(progress)
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_a_channel_stop_mid_stream_gives_stopped_then_ended(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    side = AppSide()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawner(), FakeProvider([Text("tap e1\n"), Stall()]))
    try:
        task = await started(side, cfg)
        side.send("task", text="Add bread", app="com.apple.Notes")
        await side.until("state", phase="working")
        side.send("stop")
        _, result, _ = await task_messages(side, task_id(1))
        assert (result["outcome"], result["reason"]) == ("stopped", None)
        assert (await side.until("ended"))["body"] == {"reason": "stopped"}
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_the_clients_wire_stop_mid_task_gives_stopped(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    side = AppSide()
    spawn = spawner()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, FakeProvider([Stall()]))
    try:
        task = await started(side, cfg)
        side.send("task", text="Add bread", app="com.apple.Notes")
        await side.until("state", phase="working")
        assert spawn.child.conn is not None
        await spawn.child.conn.send(fixture("stop--button"))
        _, result, _ = await task_messages(side, task_id(1))
        assert result["outcome"] == "stopped"
        assert (await side.until("ended"))["body"] == {"reason": "stopped"}
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_a_client_lost_mid_task_is_client_lost(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    side = AppSide()
    spawn = spawner()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, FakeProvider([Stall()]))
    try:
        task = await started(side, cfg)
        side.send("task", text="Add bread", app="com.apple.Notes")
        await side.until("state", phase="working")
        assert spawn.child.conn is not None
        spawn.child.conn.close()
        _, result, _ = await task_messages(side, task_id(1))
        assert (result["outcome"], result["reason"]) == ("failed", "client_lost")
        assert (await side.until("ended"))["body"] == {"reason": "peer_lost"}
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_a_task_while_busy_replaces_it_and_a_client_without_cancel_stops_the_tree(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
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
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, FakeProvider([Text("tap e1\n")]))
    try:  # F185 (ADR 0051): the second task replaces the first; this client's hello lacks task_cancelled,
        # so the hand-off fails closed: the tree stops and the second task never runs (contract § 0.3)
        task = await started(side, cfg)
        side.send("task", text="first", app="com.apple.Notes")
        await side.until("state", phase="working")
        side.send("task", text="second", app="com.apple.Notes")
        _, first, _ = await task_messages(side, task_id(1))
        assert (first["outcome"], first["reason"]) == ("stopped", "replaced")
        _, second, _ = await task_messages(side, task_id(2))
        assert (second["outcome"], second["reason"]) == ("stopped", None)
        assert (await side.until("ended"))["body"]["reason"] == "stopped"
        await asyncio.wait_for(task, 10)
        assert types(spawn).count("observe") == 1 and "task_cancel" not in types(spawn)
    finally:
        gate.set()
        await side.close(cfg)


@pytest.mark.asyncio
async def test_an_unknown_app_fails_before_working(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    side = AppSide()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawner(), FakeProvider([Text("tap e1\n")]))
    try:
        task = await started(side, cfg)
        side.send("task", text="Add bread", app="nodots")  # not a known name, not a bundle id
        _, result, order = await task_messages(side, task_id(1))
        assert (result["outcome"], result["reason"]) == ("failed", "unknown_app") and "state" not in order
        side.send("bye")
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_a_duplicate_id_gets_no_second_result(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    side = AppSide()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawner(), FakeProvider([Text("tap e1\n")]))
    try:
        task = await started(side, cfg)
        side.send("task", id=task_id(7), text="Add bread", app="com.apple.Notes")
        side.send("task", id=task_id(7), text="Add bread", app="com.apple.Notes")
        await task_messages(side, task_id(7))
        await side.until("state", phase="ready")
        side.send("bye")
        rest: list[dict[str, Any]] = []
        while (m := await side.recv())["type"] != "ended":
            rest.append(m)
        assert not [m for m in rest if m["type"] == "result"]
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_privacy_canaries(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    """Task text never leaves the brain's memory (not in stdout/stderr, the timing logs or the channel); the
    target's label may reach the app channel (ADR 0036) but nothing else."""
    side = AppSide()

    async def labelled(child: Any) -> int | None:
        conn = await child.connect()
        while True:
            message = await conn.recv(timeout=120)
            child.requests.append(message)
            if message["type"] == "observe":
                reply = observation_for(message, "observation")
                elements = copy.deepcopy(reply["body"]["elements"])
                elements[0]["label"] = "CANARYLABEL_51ab"
                reply["body"]["elements"] = elements
                await conn.send(reply)

    spawn = FakeSpawner(labelled)
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, FakeProvider([Text("tap e1\n")]))
    seen: list[dict[str, Any]] = []
    try:
        task = await started(side, cfg)
        side.send("task", text="please CANARYTASK_9f2c now", app="com.apple.Notes")
        while (m := await side.recv())["type"] != "result":
            seen.append(m)
        seen.append(m)
        side.send("bye")
        while (m := await side.recv())["type"] != "ended":
            seen.append(m)
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)
    logs = "".join(p.read_text(errors="replace") for p in (tmp_path / "logs").rglob("*") if p.is_file())
    brain_text = cfg.stdout.getvalue() + cfg.stderr.getvalue() + logs  # type: ignore[attr-defined]
    assert "CANARYTASK_9f2c" not in brain_text + repr(seen)
    assert "CANARYLABEL_51ab" not in brain_text
    assert "CANARYLABEL_51ab" in repr(seen)  # the label is shown to the user (ADR 0036)


@pytest.mark.asyncio
async def test_a_turn_that_raises_after_a_planned_step_is_never_done(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Evaluator finding: the outcome code must come only from run_one's return. A probe runs the real turn
    (one planned tap reaches the feed) and then raises: the result is failed/internal, never done."""
    real = app_turn.run_one  # F185: the task body lives in hc.cli.app_turn

    async def raising(*args: Any, **kwargs: Any) -> Any:
        await real(*args, **kwargs)
        raise RuntimeError("probe: after the planned step")

    monkeypatch.setattr(app_turn, "run_one", raising)
    side = AppSide()
    cfg = side.config(short_tmp, tmp_path, client_bin, spawner(), FakeProvider([Text("tap e1\n")]))
    try:
        task = await started(side, cfg)
        side.send("task", text="Add bread", app="com.apple.Notes")
        progress, result, _ = await task_messages(side, task_id(1))
        assert [p["kind"] for p in progress] == ["would_do"] and result["planned"] == 1
        assert (result["outcome"], result["reason"]) == ("failed", "internal")
        side.close_app()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)
