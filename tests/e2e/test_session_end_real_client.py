"""Batch A bug (F033/F034 integration), with the REAL hc-client binary: a normal end is clean. The brain
closes the session first (the client sees EOF, releases and exits 0 on its own); SIGTERM is only the
fallback. So a normal end writes no `stop` span, logs no `stopped reply not sent` and the client prints no
`hc-client: stopped...` line. A stop from the client while the body runs still gives exactly one stop span.

Offline, like F033's ClientProcessTests: HOME and the run dir are fresh temp dirs with no held-input file,
`HC_STOP_TAP=off` (no real tap), and no observe is ever sent (no AX read). Nothing can be posted. The binary
is built by `make test-brain` (`swift build --product hc-client`) before pytest runs."""

import asyncio
import io
import json
import logging
import os
import signal
import subprocess
from pathlib import Path
from typing import Any

import pytest

from hc.cli.link import Link, LinkConfig
from hc.cli.spawn import CLIENT_CANDIDATES, Child
from hc.core.clock import FakeClock
from hc.core.refs import AppRef
from hc.session.observe_once import OBSERVE_AGENT, Inbox, Outcome
from hc.session.router import Router
from hc.session.stop import StopSwitch, run_tracked
from hc.session.tap_watch import TapWatch

CLIENT = CLIENT_CANDIDATES[0]  # app/.build/debug/hc-client
APP = "com.example.handcuffs-test"


class Agent:
    """One registered agent, so a stop writes its span (as a run's Session does)."""

    agent = OBSERVE_AGENT
    target = AppRef(bundle_id=APP, pid=None, name="Test")

    def halt(self) -> None:
        pass


class Spawned:
    def __init__(self, stderr: Path) -> None:
        self.stderr = stderr
        self.children: list[subprocess.Popen[bytes]] = []

    def __call__(self, path: Path, env: dict[str, str], token_fd: int) -> Child:
        env = dict(env, HC_STOP_TAP="off", HC_OVERLAY="off")  # no real tap or window (as ClientProcessTests)
        with self.stderr.open("ab") as err:
            child = subprocess.Popen(
                [str(path)], env=env, pass_fds=(token_fd,), close_fds=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
            )  # fmt: skip
        self.children.append(child)
        return child


@pytest.fixture
def client() -> Path:
    assert CLIENT.is_file(), (
        f"{CLIENT} is missing: run `make test-brain` (or `cd app && swift build --product hc-client`)"
    )
    return CLIENT


async def session(short_tmp: Path, tmp_path: Path, client: Path, stop_from_client: bool) -> dict[str, Any]:
    home = tmp_path / "home"
    home.mkdir()
    spawned = Spawned(tmp_path / "client-stderr.txt")
    switch = StopSwitch()
    switch.register(Agent())
    tap = TapWatch(switch, live=lambda: False)
    clock = FakeClock()
    router = Router(Inbox(stopped=switch.is_stopped), switch, clock=clock, tap=tap)
    cfg = LinkConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client, spawn=spawned,
                     clock=clock, base_env={"HOME": str(home)}, stdout=io.StringIO(), stderr=io.StringIO(),
                     hello_timeout_s=10.0)  # fmt: skip
    link = Link(cfg, APP, router.handle, switch, tap=tap)

    async def work() -> Outcome:
        await asyncio.sleep(0.3)  # a few heartbeats each way
        if stop_from_client:
            assert spawned.children
            os.kill(spawned.children[0].pid, signal.SIGTERM)  # the client stops: stop{signal} on the wire
            await asyncio.Event().wait()
        return Outcome(0, stdout="done\n")

    async def body(send: Any, lost: asyncio.Event, transport_ms: float) -> Outcome:
        router.bind(send, link.timing)
        return await run_tracked(switch, OBSERVE_AGENT.id, work())

    outcome = await asyncio.wait_for(link.main(body), 30)
    assert len(spawned.children) == 1
    child = spawned.children[0]
    log = tmp_path / "logs" / "timing-20260101.jsonl"
    return {
        "code": outcome.code,
        "child": child.returncode,
        "stderr": spawned.stderr.read_text() if spawned.stderr.exists() else "",
        "spans": [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else [],
        "run_dir": cfg.run_dir,
    }


@pytest.mark.asyncio
async def test_a_normal_end_is_clean_with_the_real_client(
    short_tmp: Path, tmp_path: Path, client: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    got = await session(short_tmp, tmp_path, client, stop_from_client=False)
    assert got["code"] == 0
    assert got["child"] == 0  # it left on the brain's EOF, not on SIGTERM (143)
    assert [s["span"] for s in got["spans"] if s["span"] == "stop"] == []
    assert "stopped reply not sent" not in caplog.text
    assert "hc-client: stopped" not in got["stderr"], got["stderr"]
    assert not got["run_dir"].exists()


@pytest.mark.asyncio
async def test_a_stop_from_the_real_client_still_gives_one_stop_span(
    short_tmp: Path, tmp_path: Path, client: Path
) -> None:
    got = await session(short_tmp, tmp_path, client, stop_from_client=True)
    assert got["code"] == 15
    assert got["child"] == 128 + signal.SIGTERM
    stops = [s for s in got["spans"] if s["span"] == "stop"]
    assert len(stops) == 1 and stops[0]["outcome"] == "stopped" and stops[0]["agent"] == "agt_cli"
    assert "hc-client: stopped: signal" in got["stderr"]
    assert not got["run_dir"].exists()
