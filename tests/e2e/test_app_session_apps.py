"""F191 e2e_fake (step 8, app tree): `hc session` with a client that lists `apps_result`. Each task sends one
`apps` and its answer never reaches the app channel, the brain's stdout/stderr, the timing log or the planner.
Per-task binding (Rev 1 R3) holds across two tasks. Offline."""

import asyncio
from pathlib import Path

import pytest

from e2e.app_side import AppSide, task_id
from e2e.apps_client import CANARY, CANARY_ID, Spy, spawner
from e2e.test_app_session_tasks import client_bin, started
from hc.providers.fake import Text

__all__ = ["client_bin"]


@pytest.mark.asyncio
async def test_app_tree_names_never_logged(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    side = AppSide()
    spawn = spawner()
    planner = Spy([Text('say "hi"\n')])
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, planner)
    channel: list[str] = []
    try:
        task = await started(side, cfg)
        for n in (1, 2):
            side.send("task", text="Say hi", app="com.apple.Notes")
            while True:
                message = await side.recv()
                channel.append(repr(message))
                if message["type"] == "result" and message["body"]["task"] == task_id(n):
                    break
            await side.until("state", phase="ready")
        side.send("bye")
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)
    types = [m["type"] for m in spawn.child.requests]
    assert types.count("apps") == 2 and "act" not in types  # one per task, Rehearsal
    files = sorted((tmp_path / "logs").glob("*"))
    logs = "".join(p.read_text(encoding="utf-8") for p in files if p.is_file())
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    for where, text in (("app channel", "\n".join(channel)), ("stdout", out), ("stderr", err),
                        ("timing log", logs), ("planner", planner.bodies())):  # fmt: skip
        assert CANARY not in text and CANARY_ID not in text, where
    assert logs.count('"span":"apps"') == 2
