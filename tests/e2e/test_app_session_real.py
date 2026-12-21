"""F101 with the REAL hc-client (like test_session_end_real_client.py: HC_STOP_TAP=off, fresh HOME and run
dir, no observe ever sent, nothing posted): the app's stop line reaches the client untouched by the brain.

(a) the tree comes up (`state ready`); (b) a stop byte makes the client stop on the gesture's path with source
`button` (its `hc-client: stopped` line), the brain gets the wire stop and ends the tree as `stopped`, and the
client exits; (c) the app going away (both of its ends closed, no bye) ends the tree and the client."""

import asyncio
import subprocess
from pathlib import Path

import pytest

from e2e.app_side import AppSide
from hc.cli.session_cmd import run_session
from hc.cli.spawn import CLIENT_CANDIDATES, Child, inherited_fds

CLIENT = CLIENT_CANDIDATES[0]  # app/.build/debug/hc-client, built by `make test-brain`

pytestmark = pytest.mark.timing  # real processes, waited on with bounded timeouts


class Spawned:
    def __init__(self, stderr: Path) -> None:
        self.stderr = stderr
        self.children: list[subprocess.Popen[bytes]] = []

    def __call__(self, path: Path, env: dict[str, str], token_fd: int) -> Child:
        env = dict(env, HC_STOP_TAP="off", HC_OVERLAY="off")  # never a real tap or window in a test
        with self.stderr.open("ab") as err:
            child = subprocess.Popen(
                [str(path)],
                env=env,
                pass_fds=inherited_fds(env, token_fd),
                close_fds=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=err,
            )
        self.children.append(child)
        return child


@pytest.fixture
def client() -> Path:
    assert CLIENT.is_file(), f"{CLIENT} is missing: run `make test-brain`"
    return CLIENT


async def exited(child: subprocess.Popen[bytes], timeout: float = 10.0) -> int:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while (code := child.poll()) is None:
        assert loop.time() < deadline, "the client didn't exit"
        await asyncio.sleep(0.02)
    return code


@pytest.mark.asyncio
async def test_a_stop_byte_stops_the_real_client_on_the_button_path(
    short_tmp: Path, tmp_path: Path, client: Path
) -> None:
    side = AppSide()
    spawned = Spawned(tmp_path / "client-stderr.txt")
    cfg = side.config(short_tmp, tmp_path, client, spawned, base_env={"HOME": str(tmp_path)})
    try:
        task = asyncio.get_running_loop().create_task(run_session(cfg))
        await side.until("state", phase="ready", timeout=20)
        side.stop_byte()
        assert (await side.until("ended", timeout=20))["body"] == {"reason": "stopped"}
        assert await asyncio.wait_for(task, 20) == 15
        (child,) = spawned.children
        await exited(child)
        assert "hc-client: stopped" in (tmp_path / "client-stderr.txt").read_text()
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_the_app_going_away_ends_the_tree_and_the_client(
    short_tmp: Path, tmp_path: Path, client: Path
) -> None:
    side = AppSide()
    spawned = Spawned(tmp_path / "client-stderr.txt")
    cfg = side.config(short_tmp, tmp_path, client, spawned, base_env={"HOME": str(tmp_path)})
    try:
        task = asyncio.get_running_loop().create_task(run_session(cfg))
        await side.until("state", phase="ready", timeout=20)
        side.close_app()  # no bye: the app crashed (channel EOF and stop-line EOF together)
        assert await asyncio.wait_for(task, 20) in (0, 15)
        (child,) = spawned.children
        await exited(child)
    finally:
        await side.close(cfg)
