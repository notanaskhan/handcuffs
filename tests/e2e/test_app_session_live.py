"""F120 e2e (contract § 1 T2-T7, T10; Rev 1 E4/E7): `hc session` with the real BrainServer, the e2e
FakeSpawner and a fake client that can arm. A Live tree exists only when the spawn said so (`live_capable`,
from HC_APP_LIVE); it arms once after the hello through F036's path, reports `mode: live`, sends acts with the
tree's arm id and the task's `task_seq`, and ends Live with the tree. A Rehearsal tree never arms and sends
zero acts, whatever the channel carries. Offline; nothing is posted."""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from e2e.app_live_side import LiveClient, requests
from e2e.app_side import AppSide, task_id
from e2e.support import FakeSpawner
from e2e.test_app_session_replace import Scripts
from e2e.test_app_session_tasks import client_bin, task_messages  # noqa: F401
from hc.cli.session_cmd import run_session
from hc.providers.fake import FakeProvider, Stall, Text
from unit.safety.stage_support import lift_pre_undo_guard

PUT = [Text('put e7 "bread" at end\n')]


@pytest.fixture(autouse=True)
def _undo_guard_lifted(monkeypatch: pytest.MonkeyPatch) -> None:
    """F062: these Live tests are about F120; the pre-undo guard has its own tests."""
    lift_pre_undo_guard(monkeypatch, "com.apple.Notes")


class Tree:
    def __init__(self, short_tmp: Path, tmp_path: Path, binary: Path, client: LiveClient, provider: Any,
                 *, live: bool) -> None:  # fmt: skip
        self.side, self.client = AppSide(), client
        self.spawn = FakeSpawner(client)
        self.cfg = self.side.config(short_tmp, tmp_path, binary, self.spawn, provider, live_capable=live)
        self.states: list[dict[str, Any]] = []
        self.task: asyncio.Task[int] | None = None

    def start(self) -> None:
        self.task = asyncio.get_running_loop().create_task(run_session(self.cfg))

    async def until_state(self, **match: Any) -> dict[str, Any]:
        while True:
            message = await self.side.recv()
            if message["type"] == "ended":
                raise AssertionError(f"ended before the state: {message['body']}")
            if message["type"] == "state":
                self.states.append(message["body"])
                if all(message["body"].get(k) == v for k, v in match.items()):
                    return message["body"]

    async def until_ended(self) -> dict[str, Any]:
        while True:
            message = await self.side.recv()
            if message["type"] == "state":
                self.states.append(message["body"])
            if message["type"] == "ended":
                return message["body"]

    async def code(self) -> int:
        assert self.task is not None
        return await asyncio.wait_for(self.task, 10)

    def kinds(self, kind: str) -> list[dict[str, Any]]:
        return requests(self.spawn.child, kind)


def disarms(tree: Tree) -> list[str]:
    return [m["body"]["reason"] for m in tree.kinds("disarm")]


# --- T2 / E7: a Rehearsal tree never arms and sends zero acts
# -------------------------------------------------


@pytest.mark.asyncio
async def test_a_rehearsal_tree_never_arms_and_sends_zero_acts(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    tree = Tree(short_tmp, tmp_path, client_bin, LiveClient(), FakeProvider(PUT), live=False)
    try:
        tree.start()
        ready = await tree.until_state(phase="ready")
        assert ready["mode"] == "rehearsal" and "live_block" not in ready
        assert ready["labels"] == {"sends": True, "spends": True}  # F188 D6: the built-in labels
        tree.side.send("task", text="Add bread", app="com.apple.Notes")
        progress, result, _ = await task_messages(tree.side, task_id(1))
        assert [p["kind"] for p in progress] == ["would_do"] and result["outcome"] == "done"
        tree.side.send("bye")
        assert await tree.code() == 0
        assert tree.kinds("arm") == [] and tree.kinds("act") == []
        assert all(s["mode"] == "rehearsal" for s in tree.states)
    finally:
        await tree.side.close(tree.cfg)


# --- T3: a Live tree arms once, acts with its arm id and task_seq, and the result is done
# --------------------


@pytest.mark.asyncio
async def test_a_live_tree_arms_once_acts_and_the_result_is_done(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    tree = Tree(short_tmp, tmp_path, client_bin, LiveClient(), FakeProvider(PUT), live=True)
    try:
        tree.start()
        ready = await tree.until_state(phase="ready")
        assert ready["mode"] == "live"
        tree.side.send("task", text="Add bread", app="com.apple.Notes")
        progress, result, _ = await task_messages(tree.side, task_id(1))
        assert [(p["verb"], p["kind"]) for p in progress] == [("put", "acting")]
        assert (result["outcome"], result["reason"], result["planned"]) == ("done", None, 1)
        working = await tree.until_state(phase="ready")
        assert working["mode"] == "live"
        tree.side.send("bye")
        assert await tree.code() == 0
        [arm] = tree.kinds("arm")
        [act] = tree.kinds("act")
        assert act["body"]["arm_id"] == arm["id"] and act["body"]["task_seq"] == 1
        assert disarms(tree) == ["quit"]
        assert all(s["mode"] == "live" for s in tree.states if s["phase"] != "starting")
    finally:
        await tree.side.close(tree.cfg)


@pytest.mark.asyncio
async def test_a_live_act_that_fails_is_not_done(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    client = LiveClient(act_status="refused", act_reason="focus_changed")
    tree = Tree(short_tmp, tmp_path, client_bin, client, FakeProvider(PUT), live=True)
    try:
        tree.start()
        await tree.until_state(phase="ready", mode="live")
        tree.side.send("task", text="Add bread", app="com.apple.Notes")
        _, result, _ = await task_messages(tree.side, task_id(1))
        assert (result["outcome"], result["reason"]) == ("failed", "steps_failed")  # not a gate deny
        tree.side.send("bye")
        assert await tree.code() == 0
    finally:
        await tree.side.close(tree.cfg)


# --- T4: a refused arm ends the Live tree with live_refused
# --------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("client", "block"),
    [
        (LiveClient(caps=(), tap="absent"), "stop_gesture"),
        (LiveClient(answer="refused", reason="not_trusted"), "not_trusted"),
        (LiveClient(answer="refused", reason="secure_input"), "stop_gesture"),
        (LiveClient(answer="refused", reason="busy"), "unavailable"),
    ],
    ids=["tap_absent", "not_trusted", "secure_input", "busy"],
)
async def test_a_refused_arm_reports_the_block_and_ends_live_refused(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
    client: LiveClient,
    block: str,
) -> None:
    tree = Tree(short_tmp, tmp_path, client_bin, client, FakeProvider(PUT), live=True)
    try:
        tree.start()
        ended = await tree.until_ended()
        assert ended == {"reason": "live_refused"}
        assert [s.get("live_block") for s in tree.states if s.get("live_block")] == [block]
        assert all(s["mode"] == "rehearsal" for s in tree.states)
        assert await tree.code() == 0
        assert tree.kinds("act") == []
    finally:
        await tree.side.close(tree.cfg)


# --- T5 / E4: every stop ends Live with the tree
# --------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_channel_stop_disarms_and_ends_the_tree(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    tree = Tree(short_tmp, tmp_path, client_bin, LiveClient(), FakeProvider(PUT), live=True)
    try:
        tree.start()
        await tree.until_state(phase="ready", mode="live")
        tree.side.send("stop")
        assert await tree.until_ended() == {"reason": "stopped"}
        await tree.code()
        assert disarms(tree) == ["stop"]
    finally:
        await tree.side.close(tree.cfg)


@pytest.mark.asyncio
async def test_a_tap_that_goes_bad_while_live_stops_the_tree(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    client = LiveClient()
    tree = Tree(short_tmp, tmp_path, client_bin, client, FakeProvider(PUT), live=True)
    try:
        tree.start()
        await tree.until_state(phase="ready", mode="live")
        await client.heartbeat("unhealthy")
        assert await tree.until_ended() == {"reason": "stopped"}
        await tree.code()
        assert disarms(tree) == ["stop"]
    finally:
        await tree.side.close(tree.cfg)


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["client_stop", "channel_stop"])
async def test_a_stop_while_the_arm_answer_is_pending_never_goes_live(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
    how: str,
) -> None:
    client = LiveClient(on_arm="stop" if how == "client_stop" else "hold")
    tree = Tree(short_tmp, tmp_path, client_bin, client, FakeProvider(PUT), live=True)
    try:
        tree.start()
        await asyncio.wait_for(client.arm_seen.wait(), 10)
        if how == "channel_stop":
            tree.side.send("stop")
        ended = await tree.until_ended()
        assert ended["reason"] in ("stopped", "peer_lost")
        assert all(s["mode"] == "rehearsal" for s in tree.states)
        await tree.code()
        assert tree.kinds("act") == []
    finally:
        await tree.side.close(tree.cfg)


# --- T6: a replacement is not a stop: Live stays on
# -----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_replacement_keeps_live_and_the_new_task_acts_with_its_own_task_seq(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    planner = Scripts([Text("look\n"), Stall()], PUT)
    tree = Tree(short_tmp, tmp_path, client_bin, LiveClient(), planner, live=True)
    try:
        tree.start()
        await tree.until_state(phase="ready", mode="live")
        tree.side.send("task", text="first", app="com.apple.Notes")
        await tree.side.until("progress")
        tree.side.send("task", text="second", app="com.apple.Notes")
        _, a, _ = await task_messages(tree.side, task_id(1))
        assert (a["outcome"], a["reason"]) == ("stopped", "replaced")
        _, b, _ = await task_messages(tree.side, task_id(2))
        assert b["outcome"] == "done"
        await tree.until_state(phase="ready", mode="live")
        tree.side.send("bye")
        assert await tree.code() == 0
        [act] = tree.kinds("act")
        assert act["body"]["task_seq"] == 2
        assert disarms(tree) == ["quit"]  # never a stop in between
    finally:
        await tree.side.close(tree.cfg)


# --- T7: nothing on the channel arms
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_channel_message_arms_a_rehearsal_tree(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    tree = Tree(
        short_tmp, tmp_path, client_bin, LiveClient(), FakeProvider([Text('done "ok"\n')]), live=False
    )
    try:
        tree.start()
        await tree.until_state(phase="ready")
        tree.side.send("task", text="go live", app="com.apple.Notes")
        await task_messages(tree.side, task_id(1))
        tree.side.send("listen", id="utt_" + "a" * 20, op="start", app="com.apple.Notes")
        tree.side.send_raw(b'{"v":1,"type":"live","body":{}}\n')
        assert await tree.until_ended() == {"reason": "error"}
        await tree.code()
        assert tree.kinds("arm") == [] and tree.kinds("act") == []
        assert all(s["mode"] == "rehearsal" for s in tree.states)
    finally:
        await tree.side.close(tree.cfg)


# --- T10: a Rehearsal tree reports what would block Live
# -----------------------------------------------------


@pytest.mark.asyncio
async def test_the_rehearsal_state_carries_the_tap_block_and_a_fresh_state_when_it_clears(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    client = LiveClient(caps=(), tap="absent")
    tree = Tree(short_tmp, tmp_path, client_bin, client, FakeProvider(PUT), live=False)
    try:
        tree.start()
        ready = await tree.until_state(phase="ready")
        assert ready["live_block"] == "stop_gesture"
        await client.heartbeat("ok")
        cleared = await tree.until_state(phase="ready")
        assert "live_block" not in cleared and cleared["seq"] > ready["seq"]
        tree.side.send("bye")
        assert await tree.code() == 0
    finally:
        await tree.side.close(tree.cfg)


@pytest.mark.asyncio
async def test_the_state_labels_follow_the_sessions_labels(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F188 Rev 1 item 4: the tree reports the labels its sessions are built with (Spends off shows off)."""
    from dataclasses import replace

    from hc.session import session as session_module

    monkeypatch.setattr(
        session_module, "CLI_RUN_PROFILE", replace(session_module.CLI_RUN_PROFILE, spends=False)
    )
    tree = Tree(short_tmp, tmp_path, client_bin, LiveClient(), FakeProvider(PUT), live=False)
    try:
        tree.start()
        ready = await tree.until_state(phase="ready")
        assert ready["labels"] == {"sends": True, "spends": False}
        tree.side.send("bye")
        assert await tree.code() == 0
    finally:
        await tree.side.close(tree.cfg)
