"""F033 end to end through `hc observe` with the fake client: a client that never sends a heartbeat is
dropped after 1 s (exit 6, session lost), and `--no-release-replay` reaches the client's environment."""

import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from e2e.support import no_heartbeats, reply
from e2e.test_observe_cli import cleaned_up, observe
from hc.core.clock import SystemClock
from hc.session import observe_text as text


@pytest.fixture
def client_bin(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    yield path


@pytest.mark.timing
@pytest.mark.asyncio
async def test_a_client_without_heartbeats_is_dropped_after_one_second(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    started = time.monotonic()
    run = await observe("Notes", short_tmp, tmp_path, no_heartbeats(), client_bin, reply_grace_s=8.0,
                        clock=SystemClock())  # fmt: skip
    elapsed = time.monotonic() - started
    assert (run.code, run.out, run.err) == (text.EXIT_NO_OBSERVATION, "", text.DISCONNECTED + "\n")
    assert 0.9 < elapsed < 5
    cleaned_up(run)


@pytest.mark.asyncio
async def test_the_fake_client_heartbeats_keep_a_slow_reply_alive(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    run = await observe("Notes", short_tmp, tmp_path, reply("observation"), client_bin, clock=SystemClock())
    assert run.code == 0
    cleaned_up(run)


@pytest.mark.asyncio
@pytest.mark.parametrize("replay", [True, False])
async def test_the_kill_switch_reaches_the_client_env_only_when_set(
    short_tmp: Path, tmp_path: Path, client_bin: Path, replay: bool
) -> None:
    run = await observe("Notes", short_tmp, tmp_path, reply("observation"), client_bin, release_replay=replay)
    env = run.spawner.child.env
    assert ("HC_NO_RELEASE_REPLAY" in env) is (not replay)
    if not replay:
        assert env["HC_NO_RELEASE_REPLAY"] == "1"
