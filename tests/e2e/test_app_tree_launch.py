"""launch-live e2e_fake (human's Mac 2026-12-22, Cursor in front): "open youtube in chrome" through
the real app tree (`hc session` → AppTasks → run_one, Live seams as in test_app_tree_confirm). The task
starts in Cursor (a high-risk editor), the planner launches Google Chrome, the client verifies it, the task
moves into Chrome (F193) and reaches `done`; the launch line names Chrome, never the task's app. A launch the
client fails never ends `internal`, whatever the planner writes next. Nothing is posted."""

import asyncio
import contextlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from e2e.app_side import AppSide
from e2e.support import FakeChild, FakeSpawner, forever, observation_for
from hc.cli import session_cmd
from hc.cli.session_cmd import run_session
from hc.providers.fake import FakeProvider, Text
from hc.session.act_send import ActSender, UndoJournal

pytestmark = [pytest.mark.asyncio]
CURSOR = "com.todesktop.230313mzl4w4u92"
CHROME = "com.google.Chrome"
APPS = {CURSOR: ("Cursor", 501), CHROME: ("Google Chrome", 736)}
TYPES = ("hello", "observe", "observation", "act", "act_result", "task_cancel", "task_cancelled", "apps",
         "apps_result", "bring_forward", "bring_forward_done", "bring_back", "bring_back_done")  # fmt: skip


@dataclass
class Client:
    """The fake hc-client: observes answer as the app they name; `apps` lists Cursor and Chrome; a launch act
    answers `launch` (status, reason), every other act verified."""

    launch: tuple[str, str | None] = ("verified", None)
    off_stage: int = (
        0  # observes of the task's own app that say off_stage after a launch (Chrome came forward)
    )
    seen: list[dict[str, Any]] = field(default_factory=list)
    observes: int = 0

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [m for m in self.seen if m["type"] == kind]

    async def __call__(self, child: FakeChild) -> int | None:
        child.capabilities, child.tap, child.types = ("stop_tap",), "ok", TYPES
        conn = await child.connect()
        while True:
            try:
                message = await conn.recv(timeout=60)
            except Exception:
                break
            self.seen.append(message)
            kind, body = message["type"], message["body"]
            if kind == "observe":
                bundle = body["app"]["bundle_id"]
                name, pid = APPS[bundle]
                self.observes += 1
                extra: dict[str, Any] = {}
                if bundle == CURSOR and self.off_stage > 0 and self.of("act"):
                    self.off_stage -= 1
                    extra = {"reach": "off_stage", "elements": [], "window": None, "capability": "ax_partial",
                             "app_language": None, "walk_us": 0}  # fmt: skip
                await conn.send(observation_for(message, "observation", gen=41 + self.observes,
                                                app={"bundle_id": bundle, "name": name, "pid": pid},
                                                **extra))  # fmt: skip
            elif kind == "bring_forward":
                await conn.send({"agent": message["agent"], "id": "msg_bfdone000001", "ts_ns": 1, "v": 1,
                                 "type": "bring_forward_done",
                                 "body": {"action_id": body["action_id"], "status": "ok", "reason": None,
                                          "home_bundle_id": CHROME, "reach_us": 195000,
                                          "return_us": 0}})  # fmt: skip
            elif kind == "bring_back":
                await conn.send({"agent": message["agent"], "id": "msg_bbdone000001", "ts_ns": 1, "v": 1,
                                 "type": "bring_back_done",
                                 "body": {"action_id": body["action_id"], "status": "restored",
                                          "reason": None, "return_us": 31000}})  # fmt: skip
            elif kind == "apps":
                listed = [
                    {"bundle_id": b, "name": n, "pids": [p], "installed": True} for b, (n, p) in APPS.items()
                ]
                await conn.send({"agent": message["agent"], "id": "msg_0061appsresult", "ts_ns": 1, "v": 1,
                                 "type": "apps_result",
                                 "body": {"apps": listed, "reason": None, "reply_to": message["id"],
                                          "status": "listed", "truncated": False}})  # fmt: skip
            elif kind == "task_cancel":
                ack = {"task_seq": body["task_seq"], "released": 0, "failed": 0, "hold": "none"}
                await conn.send({"agent": message["agent"], "body": ack, "id": "msg_" + "c" * 16, "ts_ns": 2,
                                 "type": "task_cancelled", "v": 1})  # fmt: skip
            elif kind == "act":
                status, reason = self.launch if body["args"]["op"] == "launch" else ("verified", None)
                await conn.send({"agent": message["agent"], "id": "msg_actresult0001", "ts_ns": 1, "v": 1,
                                 "type": "act_result",
                                 "body": {"action_id": body["action_id"], "status": status, "reason": reason,
                                          "ax_error": None, "readback": None, "act_us": 1200,
                                          "verify_us": 300 if status == "verified" else None,
                                          "range": None, "via": None}})  # fmt: skip
        await forever()
        return None


class Turns:
    """The planner: request k gets `replies[k]` (one whole reply), every later request an empty turn."""

    name = "fake"
    url_hash = None

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.requests: list[Any] = []

    def stream(self, request: Any) -> Any:
        self.requests.append(request)
        n = len(self.requests) - 1
        reply = self.replies[n] if n < len(self.replies) else ""
        return FakeProvider([Text(reply + "\n")] if reply else []).stream(request)


@pytest.fixture
def live_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    """F120's two seams on the instance only (as test_app_tree_confirm), with the act sender's lines going to
    the running task's feed like production (`Tree.act_line`)."""
    real = session_cmd.Tree

    def make(cfg: Any, switch: Any) -> Any:
        tree = real(cfg, switch)

        def act_sender(link: Any) -> ActSender:
            return ActSender(stopped=switch.is_stopped, clock=cfg.clock, outbox=link.outbox,
                             arm_id=lambda: "msg_testarm00001", emit=tree.act_line, timing=link.timing,
                             journal=UndoJournal())  # fmt: skip

        tree.live = lambda: True
        tree.act_sender = act_sender
        tree.tasks.live_feed = True  # a Live-capable tree's feed (session_cmd: `lives.capable`)
        return tree

    monkeypatch.setattr(session_cmd, "Tree", make)


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


async def task_in_cursor(short_tmp: Path, tmp_path: Path, client_bin: Path, client: Client,
                         planner: Turns) -> tuple[list[dict[str, Any]], dict[str, Any], Turns]:  # fmt: skip
    side = AppSide()
    cfg = side.config(short_tmp, tmp_path, client_bin, FakeSpawner(client), provider=planner)
    task = asyncio.get_running_loop().create_task(run_session(cfg))
    progress: list[dict[str, Any]] = []
    try:
        await side.until("state", phase="ready")
        side.send("task", text="open youtube in chrome", app=CURSOR)
        while True:
            message = await side.recv(timeout=20)
            if message["type"] == "progress":
                progress.append(message["body"])
            elif message["type"] == "result":
                return progress, message["body"], planner
    finally:
        side.send("bye")
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, 5)
        await side.close(cfg)


async def test_open_youtube_in_chrome_from_cursor_moves_into_chrome_and_is_done(
    short_tmp: Path, tmp_path: Path, client_bin: Path, live_tree: None
) -> None:
    client = Client()
    planner = Turns('launch "Google Chrome"', "keys cmd+t", 'done "YouTube is open"')
    progress, result, _ = await task_in_cursor(short_tmp, tmp_path, client_bin, client, planner)
    assert (result["outcome"], result["reason"]) == ("done", None), result
    acts = [m["body"] for m in client.of("act")]
    assert [a["args"]["op"] for a in acts] == ["launch", "keys"]
    assert acts[0]["args"]["bundle_id"] == CHROME
    assert acts[1]["app"]["bundle_id"] == CHROME  # the task moved into Chrome (F193)
    assert [m["body"]["app"]["bundle_id"] for m in client.of("observe")][-1] == CHROME
    launch = next(p for p in progress if p["verb"] == "launch")
    assert launch["app"] == CHROME  # "Opening Google Chrome", not "Opening Cursor"


@pytest.mark.parametrize("off_stage", [0, 1])  # 1: Chrome came forward, Cursor is brought back (second repro)
@pytest.mark.parametrize(("then", "ending"), [
    ('fail "I could not open Chrome"', ("failed", "gave_up")),
    ('launch "Google Chrome"', ("failed", "launch_failed")),
    ("keys cmd+t", ("partial", "steps_failed")),  # chrome-typing: the launch failed in the app, not a denial
    ("", ("failed", "launch_failed")),
])  # fmt: skip
async def test_a_failed_launch_from_cursor_never_ends_internal(
    short_tmp: Path, tmp_path: Path, client_bin: Path, live_tree: None, then: str, ending: tuple[str, Any],
    off_stage: int,
) -> None:  # fmt: skip
    """The 15:38 repro: the launch failed, Chrome had come forward, Cursor was brought forward, the planner
    wrote `fail`; the bring-forward's own record was counted `internal` ("Something went wrong")."""
    client = Client(launch=("failed", "timeout"), off_stage=off_stage)
    planner = Turns('launch "Google Chrome"', then)
    _progress, result, _ = await task_in_cursor(short_tmp, tmp_path, client_bin, client, planner)
    assert (result["outcome"], result["reason"]) == ending, result
    if ending[1] == "launch_failed":
        assert result.get("app_name") == "Google Chrome"
    if off_stage:
        assert client.of("bring_forward") and client.of("bring_back")
