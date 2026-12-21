"""F185 e2e_fake: `hc session` with the real BrainServer, the e2e FakeSpawner/FakeChild and a per-task
scripted planner; the test plays the menu-bar app. A task submitted while one runs replaces it: A's stream
is closed, A gets `result{stopped, replaced}` before B's `working`, the client gets one `task_cancel`
(agent-scoped) and B observes only after the client's `task_cancelled`; a late observation of A never feeds
B; three quick submits run only the last; a Stop during the hand-off wins. Rehearsal: no act,
bring_forward, bring_back or arm is ever sent."""

import asyncio
import copy
from collections.abc import AsyncGenerator, Sequence
from pathlib import Path
from typing import Any

import pytest

from e2e.app_side import AppSide, task_id
from e2e.support import FakeChild, FakeSpawner, observation_for
from e2e.test_app_session_tasks import client_bin, started, task_messages  # noqa: F401  (fixture)
from hc.providers.base import ProviderRequest
from hc.providers.fake import FakeProvider, Stall, Step, Text

CANCEL_TYPES = ["hello", "observe", "observation", "task_cancel", "task_cancelled"]
NEVER = {"act", "bring_forward", "bring_back", "arm"}


class Scripts:
    """A planner whose k-th stream plays scripts[k] (the last one again past the end); records each close."""

    name = "fake"
    url_hash = None

    def __init__(self, *scripts: Sequence[Step], by_task: dict[str, Sequence[Step]] | None = None) -> None:
        self.scripts = [list(s) for s in scripts]
        self.by_task = {k: list(v) for k, v in (by_task or {}).items()}  # a task text in the prompt picks it
        self.streams = 0
        self.closed: list[bool] = []

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Any]:
        index = self.streams
        self.streams += 1
        self.closed.append(False)
        picked = [s for key, s in self.by_task.items() if key in request.prompt]
        fake = FakeProvider(picked[0] if picked else self.scripts[min(index, len(self.scripts) - 1)])
        try:
            async for chunk in fake.stream(request):
                yield chunk
        finally:
            self.closed[index] = True


class Client:
    """The FakeChild behaviour: lists task_cancelled; answers observes (A's first one can be held) and each
    task_cancel (after answering any held observe, as the real client's shared queue does)."""

    def __init__(self, *, hold_observe: int | None = None, ack_gate: asyncio.Event | None = None) -> None:
        self.log: list[tuple[str, dict[str, Any]]] = []
        self.hold = hold_observe  # the observe number (1-based) left unanswered until the task_cancel
        self.held: dict[str, Any] | None = None
        self.ack_gate = ack_gate
        self.observes = 0

    async def __call__(self, child: FakeChild) -> int | None:
        child.types = tuple(CANCEL_TYPES)
        conn = await child.connect()
        while True:
            message = await conn.recv(timeout=120)
            child.requests.append(message)
            self.log.append(("got", message))
            if message["type"] == "observe":
                self.observes += 1
                if self.hold == self.observes:
                    self.held = message
                    continue
                await conn.send(observation_for(message, "observation", gen=40 + self.observes))
            elif message["type"] == "task_cancel":
                if self.held is not None:  # A's late observation: a screen without e1
                    late = observation_for(self.held, "observation", gen=60)
                    late["body"]["elements"] = [e for e in late["body"]["elements"] if e["ref"] != "e1"]
                    await conn.send(late)
                    self.held = None
                if self.ack_gate is not None:
                    await self.ack_gate.wait()
                seq = message["body"]["task_seq"]
                body = {"task_seq": seq, "released": 0, "failed": 0, "hold": "none"}
                ack = {"agent": message["agent"], "body": body, "id": "msg_" + "a" * 16, "ts_ns": 2,
                       "type": "task_cancelled", "v": 1}  # fmt: skip
                self.log.append(("sent", copy.deepcopy(ack)))
                await conn.send(ack)

    def order(self) -> list[str]:
        return [f"{way}:{m['type']}" for way, m in self.log if m["type"] in ("observe", "task_cancel",
                                                                              "task_cancelled")]  # fmt: skip


async def until_streams(planner: Scripts, n: int) -> None:
    for _ in range(2000):
        if planner.streams >= n:
            return
        await asyncio.sleep(0.005)
    raise AssertionError("the planner was never asked")


@pytest.mark.asyncio
async def test_a_task_mid_stream_is_replaced_after_the_client_ack(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    """F066 streams A's lines as they arrive: A's `look` runs before B; A's `tap`, still streaming at the
    cancel instant, never runs (the reader is closed in A's bounded unwind)."""
    side, client = AppSide(), Client()
    planner = Scripts([Text("look\n"), Text("tap e1\n", delay_s=0.5), Stall()],
                      [Text("tap e1\n"), Text('done "ok"\n')])  # fmt: skip
    spawn = FakeSpawner(client)
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, planner)
    try:
        task = await started(side, cfg)
        side.send("task", text="first", app="com.apple.Notes")
        first = await side.until("progress")
        assert (first["body"]["task"], first["body"]["verb"]) == (task_id(1), "look")
        side.send("task", text="second", app="com.apple.Notes")
        a_progress, a, _ = await task_messages(side, task_id(1))
        assert (a["outcome"], a["reason"], a["agent"]) == ("stopped", "replaced", "agt_cli")
        assert a_progress == [] and planner.closed[0]  # the look line came before; nothing of A after it
        working = await side.until("state", phase="working")
        b_progress, b, _ = await task_messages(side, task_id(2))
        assert (b["outcome"], b["reason"]) == ("done", None) and [p["verb"] for p in b_progress] == ["tap"]
        assert working["body"]["app"]["bundle_id"] == "com.apple.Notes"
        assert client.order() == ["got:observe", "got:task_cancel", "sent:task_cancelled", "got:observe"]
        cancel = next(m for way, m in client.log if m["type"] == "task_cancel")
        assert cancel["agent"] == "agt_cli" and cancel["body"] == {"task_seq": 1}
        side.send("bye")
        await asyncio.wait_for(task, 10)
        assert not NEVER & {m["type"] for m in spawn.child.requests}
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_no_ready_between_a_and_b(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:  # noqa: F811
    side, client = AppSide(), Client()
    planner = Scripts([Stall()], [Text("look\n")])
    spawn = FakeSpawner(client)
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, planner)
    try:
        task = await started(side, cfg)
        side.send("task", text="first", app="com.apple.Notes")
        await until_streams(planner, 1)
        side.send("task", text="second", app="com.apple.Notes")
        seen: list[tuple[str, Any]] = []
        while True:
            message = await side.recv()
            seen.append((message["type"], message["body"].get("phase") or message["body"].get("task")))
            if message["type"] == "result" and message["body"]["task"] == task_id(2):
                break
        a_at = seen.index(("result", task_id(1)))
        b_working = seen.index(("state", "working"), a_at)
        assert ("state", "ready") not in seen[a_at:b_working]
        side.send("bye")
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_a_late_observation_of_a_is_not_bs(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:  # noqa: F811
    side, client = AppSide(), Client(hold_observe=1)
    planner = Scripts([Text("tap e1\n")])
    spawn = FakeSpawner(client)
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, planner)
    try:
        task = await started(side, cfg)
        side.send("task", text="first", app="com.apple.Notes")
        for _ in range(2000):
            if client.held is not None:
                break
            await asyncio.sleep(0.005)
        side.send("task", text="second", app="com.apple.Notes")
        _, a, _ = await task_messages(side, task_id(1))
        _, b, _ = await task_messages(side, task_id(2))
        assert (a["outcome"], a["reason"]) == ("stopped", "replaced")
        assert (b["outcome"], b["reason"], b["planned"]) == ("done", None, 1)  # e1 known: B's own observation
        side.send("bye")
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_three_quick_submits_run_only_the_last(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    side, client = AppSide(), Client()
    planner = Scripts([Stall()], by_task={"third task": [Text("tap e1\n")]})  # one and two never finish
    spawn = FakeSpawner(client)
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, planner)
    try:
        task = await started(side, cfg)
        for text in ("first task", "second task", "third task"):
            side.send("task", text=text, app="com.apple.Notes")
            await asyncio.sleep(0.03)
        results: dict[str, dict[str, Any]] = {}
        progress: dict[str, int] = {}
        while len(results) < 3:
            message = await side.recv()
            if message["type"] == "progress":
                progress[message["body"]["task"]] = progress.get(message["body"]["task"], 0) + 1
            elif message["type"] == "result":
                results[message["body"]["task"]] = message["body"]
        assert [(results[task_id(n)]["outcome"], results[task_id(n)]["reason"]) for n in (1, 2)] == [
            ("stopped", "replaced"), ("stopped", "replaced")]  # fmt: skip
        assert results[task_id(3)]["outcome"] == "done" and set(progress) == {task_id(3)}
        assert [m["type"] for m in spawn.child.requests].count("task_cancel") <= 2  # one per started task
        side.send("bye")
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_stop_during_the_handoff_wins(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:  # noqa: F811
    side, client = AppSide(), Client(ack_gate=asyncio.Event())
    planner = Scripts([Stall()], [Text("tap e1\n")])
    spawn = FakeSpawner(client)
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, planner)
    try:
        task = await started(side, cfg)
        side.send("task", text="first", app="com.apple.Notes")
        await until_streams(planner, 1)
        side.send("task", text="second", app="com.apple.Notes")
        _, a, _ = await task_messages(side, task_id(1))
        for _ in range(2000):
            if any(m["type"] == "task_cancel" for m in spawn.child.requests):
                break
            await asyncio.sleep(0.005)
        side.send("stop")
        _, b, _ = await task_messages(side, task_id(2))
        ended = await side.until("ended")
        assert (a["reason"], b["outcome"], b["reason"]) == ("replaced", "stopped", None)
        assert ended["body"]["reason"] == "stopped"
        assert [m["type"] for m in spawn.child.requests].count("observe") == 1  # B never observed
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_rehearsal_sequence(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:  # noqa: F811
    """Step 9: whatever A showed, then A stopped (replaced), then B's would-do lines; nothing that acts is
    sent.
    In Rehearsal a turn's lines come out together once its stream ends (B-14), so a task still running when it
    is replaced has shown none: the line order with A's lines is the app's (TaskReplaceBarTests) and the real
    serve loop's (test_app_tasks_replace)."""
    side, client = AppSide(), Client()
    planner = Scripts([Stall()], [Text("tap e1\nlook\n")])
    spawn = FakeSpawner(client)
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, planner)
    try:
        task = await started(side, cfg)
        side.send("task", text="first", app="com.apple.Notes")
        await until_streams(planner, 1)
        side.send("task", text="second", app="com.apple.Notes")
        seq: list[tuple[str, str, Any]] = []
        while True:
            message = await side.recv()
            if message["type"] in ("progress", "result"):
                body = message["body"]
                seq.append((message["type"], body["task"], body.get("kind") or body.get("reason")))
                if message["type"] == "result" and body["task"] == task_id(2):
                    break
        assert seq == [("result", task_id(1), "replaced"), ("progress", task_id(2), "would_do"),
                       ("progress", task_id(2), "would_do"), ("result", task_id(2), None)]  # fmt: skip
        side.send("bye")
        await asyncio.wait_for(task, 10)
        assert not NEVER & {m["type"] for m in spawn.child.requests}
    finally:
        await side.close(cfg)
