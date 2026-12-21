"""Bar-task results that must say what really happened (live finding 2026-12-18, handcuffs-dev.app).

- The client the menu-bar app spawns had no Accessibility grant (TCC: responsible dev.handcuffs.app, denied).
  Its first observe's reach check threw `accessibilityNotTrusted` and it exited 3; the brain saw a lost
  client (`peer_lost` stop) and the task bar said "the connection to the app was lost". The task now reports
  `failed/not_trusted`, exactly as `hc run` exits 3 with its "grant Accessibility" line.
- An off-stage target (its window in the Stage Manager strip) in Rehearsal is `failed/unreachable`, and the
  tree goes on (state `ready`, then a normal quit).
- A client that just disappears is still `client_lost` (tests/e2e/test_app_session_tasks.py).
Fake client only; nothing is posted."""

import asyncio
from pathlib import Path

import pytest

from e2e.app_side import AppSide, task_id
from e2e.support import FakeChild, FakeSpawner, observation_for
from hc.cli.session_cmd import run_session
from hc.providers.fake import FakeProvider, Text
from hc.session import observe_text

pytestmark = pytest.mark.asyncio


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


async def off_stage(child: FakeChild) -> int | None:
    conn = await child.connect()
    gen = 40  # F120: rising, like the real client (an app tree keeps one gen floor across tasks)
    while True:
        message = await conn.recv(timeout=120)
        child.requests.append(message)
        if message["type"] == "observe":
            gen += 1
            body = {"reach": "off_stage", "elements": [], "window": None, "capability": "ax_partial",
                    "app_language": None, "walk_us": 0, "gen": gen}  # fmt: skip
            await conn.send(observation_for(message, "observation", **body))


async def not_trusted(child: FakeChild) -> int | None:
    """The real client's ObserveService: a reach check that throws `accessibilityNotTrusted` terminates it
    with ClientExit.exitAccessibilityNotTrusted (3) before it answers."""
    conn = await child.connect()
    while True:
        message = await conn.recv(timeout=120)
        child.requests.append(message)
        if message["type"] == "observe":
            conn.close()
            return observe_text.CLIENT_NOT_TRUSTED


async def test_a_client_without_accessibility_is_not_trusted_not_client_lost(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    side = AppSide()
    spawn = FakeSpawner(not_trusted)
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, FakeProvider([Text("tap e1\n")]))
    try:
        task = asyncio.get_running_loop().create_task(run_session(cfg))
        await side.until("state", phase="ready")
        side.send("task", text="read the title of this page", app="com.apple.Notes")
        result = (await side.until("result", task=task_id(1)))["body"]
        assert (result["outcome"], result["reason"]) == ("failed", "not_trusted")
        assert (await side.until("ended"))["body"] == {"reason": "peer_lost"}  # no client: the tree ends
        assert await asyncio.wait_for(task, 10) == observe_text.EXIT_NOT_TRUSTED
        assert observe_text.GRANT_ACCESSIBILITY in cfg.stderr.getvalue()  # type: ignore[attr-defined]
    finally:
        await side.close(cfg)


async def test_an_off_stage_app_is_unreachable_and_the_tree_goes_on(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    side = AppSide()
    spawn = FakeSpawner(off_stage)
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, FakeProvider([Text("tap e1\n")]))
    try:
        task = asyncio.get_running_loop().create_task(run_session(cfg))
        await side.until("state", phase="ready")
        side.send("task", text="open a new tab", app="com.apple.Notes")
        result = (await side.until("result", task=task_id(1)))["body"]
        assert (result["outcome"], result["reason"]) == ("failed", "unreachable")
        assert (await side.until("state"))["body"]["phase"] == "ready"  # the tree goes on
        side.send("task", text="open a new tab", app="com.apple.Notes")  # and takes the next task
        result = (await side.until("result", task=task_id(2)))["body"]
        assert (result["outcome"], result["reason"]) == ("failed", "unreachable")
        side.send("bye")
        assert await asyncio.wait_for(task, 10) == 0
        assert not any(m["type"] in ("act", "bring_forward") for m in spawn.child.requests)
    finally:
        await side.close(cfg)
