"""F101: the app's stop line is passed to the client only through `client_env` + `pass_fds` (M14), never
copied from the parent env; `hc run` never passes one; the app-tree prompter cancels every
confirmation (I6)."""

import asyncio
import subprocess
from pathlib import Path
from typing import Any

import pytest

from hc.app.prompter import AppPrompter
from hc.cli import spawn


def test_client_env_writes_the_stop_fd_only_when_given() -> None:
    base = {"HOME": "/h", "HC_APP_STOP_FD": "7", "HC_APP_FD": "3"}
    plain = spawn.client_env(9, Path("/s"), base)
    assert "HC_APP_STOP_FD" not in plain and "HC_APP_FD" not in plain  # never copied from the parent
    tree = spawn.client_env(9, Path("/s"), base, app_stop_fd=11)
    assert tree["HC_APP_STOP_FD"] == "11" and "HC_APP_FD" not in tree


@pytest.mark.parametrize("bad", [0, 2, 9])
def test_the_stop_fd_must_be_separate_and_at_least_3(bad: int) -> None:
    with pytest.raises(ValueError):
        spawn.client_env(9, Path("/s"), {}, app_stop_fd=bad)


def test_spawn_passes_exactly_the_token_and_the_stop_line(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    class Popen:
        def __init__(self, args: Any, **kw: Any) -> None:
            seen.append(kw)

    monkeypatch.setattr(spawn.subprocess, "Popen", Popen)
    spawn.spawn_client(Path("/opt/hc-client"), spawn.client_env(9, Path("/s"), {}, app_stop_fd=12), 9)
    spawn.spawn_client(Path("/opt/hc-client"), spawn.client_env(9, Path("/s"), {}), 9)
    assert [kw["pass_fds"] for kw in seen] == [(9, 12), (9,)]
    assert all(kw["close_fds"] is True and kw["stdin"] == subprocess.DEVNULL for kw in seen)
    # G-B3: an app tree's client stays in the tree's group; `hc run`'s leads its own session (ADR 0046)
    assert [kw["start_new_session"] for kw in seen] == [False, True]
    assert all("process_group" not in kw and "preexec_fn" not in kw for kw in seen)


def test_start_client_hands_the_stop_fd_through() -> None:
    got: list[dict[str, str]] = []

    def fake(path: Path, env: dict[str, str], token_fd: int) -> Any:
        got.append(env)
        return object()

    spawn.start_client(Path("/opt/hc-client"), "ab" * 32, Path("/s"), fake, {}, app_stop_fd=40)
    assert got[0]["HC_APP_STOP_FD"] == "40"


@pytest.mark.asyncio
@pytest.mark.parametrize("tier", ["must", "heads_up"])
async def test_an_app_tree_card_the_app_never_shows_cancels_both_tiers(tier: str) -> None:
    """F153 (was AppTreePrompter, F101 Rev 2 R3): with no `confirm_view{shown}` from the app, a must prompt
    and a heads-up countdown both cancel (never proceed on expiry); the app is told the card closed."""
    from hc.session.confirm import Cancelled, ConfirmQueue
    from unit.session.support import FakeAsyncClock, heads_up, request, settle

    clock = FakeAsyncClock()
    lines: list[bytes] = []
    prompter = AppPrompter(send=lines.append, clock=clock, task="tsk_0000000000000001", stopped=lambda: False,
                           err=lambda _: None)  # fmt: skip
    queue = ConfirmQueue(prompter, clock=clock)
    task = asyncio.create_task(queue.submit(heads_up() if tier == "heads_up" else request()))
    await settle()
    clock.advance(60.0)  # well past the show limit, the countdown and the must timeout
    await settle()
    assert task.done() and isinstance(task.result(), Cancelled)
    assert [line.split(b'"type":"')[1][:13] for line in lines] == [b'confirm_show"', b"confirm_close"]
