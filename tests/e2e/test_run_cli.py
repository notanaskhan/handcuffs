"""F030 e2e_fake: `hc run` with the real BrainServer, a fake spawner, an in-process FakeClient and a scripted
FakeProvider injected through the session config. Offline; nothing is posted."""

import asyncio
import io
import json
import os
import signal
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from e2e.support import FakeChild, FakeSpawner, forever, observation_for
from hc.cli import run_cmd
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.base import Chunk, ProviderRequest
from hc.providers.fake import Fail, FakeProvider, Text
from hc.providers.routing import RoutingError
from hc.safety import hard_deny, risk
from hc.session import live_text, planner_route
from hc.session import run_text as text
from hc.session.run_once import RunSettings

THREE = [Text("tap e1\n"), Text('put e7 "bread" at end\n'), Text('say "Added bread."\n')]
HOSTS = frozenset({"com.apple.Terminal"})
WHO = "[cli · Notes]"
CANARY = "CANARY-e2e-5b1d"


def record_everything(child: FakeChild) -> Any:
    async def run() -> None:
        request = await child.observe_request()
        assert child.conn is not None
        await child.conn.send(observation_for(request, "observation"))
        while True:
            child.requests.append(await child.conn.recv(timeout=60))

    return run()


async def recorder(child: FakeChild) -> int | None:
    await record_everything(child)
    await forever()
    return None


@dataclass
class Run:
    code: int
    out: str
    err: str
    spawner: FakeSpawner
    cfg: RunConfig
    sessions: list[Any]


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


async def run(short_tmp: Path, tmp_path: Path, client: Path, provider: Any, *, task: str = "Add bread",
              app: str = "Notes", live: bool = False, hosts: frozenset[str] | None = HOSTS,
              monkeypatch: pytest.MonkeyPatch | None = None) -> Run:  # fmt: skip
    spawner = FakeSpawner(recorder)
    sessions: list[Any] = []
    if monkeypatch is not None:
        real = run_cmd.build_session

        def spy(**kw: Any) -> Any:
            got = real(**kw)
            sessions.append(got)
            return got

        monkeypatch.setattr(run_cmd, "build_session", spy)
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client, spawn=spawner,
                    clock=FakeClock(), base_env={"HOME": "/Users/nobody"}, stdout=io.StringIO(),
                    stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: hosts,
                    settings=RunSettings(loop=False, provider=provider, model="fake-model",
                                         reply_grace_s=1.0))  # fmt: skip
    code = await asyncio.wait_for(run_task(RunArgs(task, app, live), cfg), 20)
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    return Run(code, out, err, spawner, cfg, sessions)


def spans(tmp_path: Path) -> list[dict[str, Any]]:
    path = tmp_path / "logs" / "timing-20260101.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def cleaned_up(result: Run) -> None:
    for child in result.spawner.children:
        assert child.returncode is not None
    assert not (result.cfg.run_dir / "brain.sock").exists()
    assert not result.cfg.run_dir.exists()


def released(result: Run) -> None:
    (session,) = result.sessions
    assert session.claims.holder("com.apple.Notes") is None


def nothing_started(result: Run) -> None:
    assert result.spawner.children == [] and not result.cfg.run_dir.exists()


@pytest.mark.asyncio
async def test_three_planned_events_zero_acts_and_rehearsal_header(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE), monkeypatch=monkeypatch)
    assert (result.code, result.err) == (0, ""), result.err
    lines = result.out.splitlines()
    assert lines[0] == text.header("cli", "Notes") and "Rehearsal" in lines[0]
    events = [line for line in lines if line.startswith(("planned:", "denied:"))]
    assert [e.split()[4] for e in events] == ["tap", "put", "say"]
    humans = [line for line in lines if not line.startswith("{")]
    assert all(WHO in line for line in humans)
    records = [json.loads(line) for line in lines if line.startswith("{")]
    assert len(records) == 3 and all(
        (r["agent"], r["app"]) == ("agt_cli", "com.apple.Notes") for r in records
    )
    child = result.spawner.child
    assert [m["type"] for m in child.requests] == ["observe"]  # zero act messages reached the client
    released(result)
    cleaned_up(result)


@pytest.mark.asyncio
async def test_every_timing_line_has_agent_and_app(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE))
    rows = spans(tmp_path)
    assert {r["span"] for r in rows} >= {"transport", "observe", "prompt", "ttft", "inference"}
    assert all((r["agent"], r.get("app")) == ("agt_cli", "com.apple.Notes") for r in rows)


@pytest.mark.asyncio
async def test_live_without_a_terminal_rehearses(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    """F036: exit 13 is retired. --live with no terminal says so and the run rehearses (no arm is sent)."""
    result = await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE), live=True)
    assert (result.code, result.err) == (0, live_text.LIVE_NEEDS_TTY + "\n"), result.err
    assert result.out.splitlines()[0] == text.header("cli", "Notes")
    assert [m["type"] for m in result.spawner.child.requests] == ["observe"]


@pytest.mark.asyncio
async def test_unknown_host_refuses_with_exit_8(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    result = await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE), hosts=None)
    assert (result.code, result.out, result.err) == (8, "", text.HOST_UNKNOWN + "\n")
    assert "ssh" in text.HOST_UNKNOWN and "tmux" in text.HOST_UNKNOWN and "safety" in text.HOST_UNKNOWN
    nothing_started(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("app", ["com.apple.Terminal", "dev.handcuffs.client"])
async def test_host_or_client_as_target_refuses_with_exit_8(short_tmp: Path, tmp_path: Path,
                                                            client_bin: Path, app: str) -> None:  # fmt: skip
    result = await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE), app=app)
    assert (result.code, result.out, result.err) == (8, "", text.SELF_TARGET + "\n")  # no header first
    nothing_started(result)


@pytest.mark.asyncio
async def test_corrupt_rules_exit_10_before_spawning(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.setattr(hard_deny, "_read_default", lambda: "not = [toml")
    hard_deny.default_rules.cache_clear()
    try:
        result = await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE))
    finally:
        hard_deny.default_rules.cache_clear()
        risk.default_rules.cache_clear()
    assert (result.code, result.out, result.err) == (10, "", text.RULES_BROKEN + "\n")  # no header first
    nothing_started(result)


@pytest.mark.asyncio
async def test_missing_routing_config_exits_9(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    def broken(**_: Any) -> Any:
        raise RoutingError("no routing config: create it")

    monkeypatch.setattr(planner_route, "load_router", broken)
    result = await run(short_tmp, tmp_path, client_bin, None)
    assert (result.code, result.out, result.err) == (9, "", "hc: no routing config: create it\n")
    nothing_started(result)


@pytest.mark.asyncio
async def test_task_far_over_its_cap_exits_2(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    result = await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE), task="y" * 5000)
    assert result.code == 2 and "y" not in result.err
    nothing_started(result)


@pytest.mark.asyncio
async def test_provider_error_exits_11_and_releases(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    provider = FakeProvider([Text("tap e1"), Fail(f"boom {CANARY}")])  # F066: no complete line runs first
    result = await run(short_tmp, tmp_path, client_bin, provider, monkeypatch=monkeypatch)
    assert result.code == 11 and "planned:" not in result.out and CANARY not in result.out + result.err
    released(result)
    cleaned_up(result)


class Interrupting:
    name = "fake"

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        yield Chunk(0, "tap e1")  # F066: no newline, so no line is complete (it would run at once)
        os.kill(os.getpid(), signal.SIGINT)
        await asyncio.Event().wait()


@pytest.mark.asyncio
async def test_sigint_mid_turn_exits_130_releases_and_cleans_up(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        result = await run(short_tmp, tmp_path, client_bin, Interrupting(), monkeypatch=monkeypatch)
    finally:
        signal.signal(signal.SIGINT, original)
    assert (result.code, result.err) == (130, "hc: interrupted.\n")
    assert "planned:" not in result.out
    released(result)
    cleaned_up(result)


@pytest.mark.asyncio
async def test_canary_in_task_and_label_never_reaches_the_timing_file_or_stderr(
    short_tmp: Path, tmp_path: Path, client_bin: Path, caplog: pytest.LogCaptureFixture
) -> None:
    result = await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE), task=f"Add {CANARY}")
    assert result.code == 0
    timing = (tmp_path / "logs" / "timing-20260101.jsonl").read_text()
    assert CANARY not in timing and CANARY not in result.err and CANARY not in caplog.text
    assert CANARY not in result.out  # the task is never echoed


@pytest.mark.asyncio
@pytest.mark.parametrize("tap", ["absent", "unhealthy", None])
async def test_rehearsal_still_works_without_the_tap(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                                     monkeypatch: pytest.MonkeyPatch,
                                                     tap: str | None) -> None:  # fmt: skip
    """F035 test step 4: no `stop_tap` in the hello and a bad tap in every heartbeat; the turn still runs."""
    monkeypatch.setattr(FakeChild, "capabilities", ())
    monkeypatch.setattr(FakeChild, "tap", tap)
    result = await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE), monkeypatch=monkeypatch)
    assert (result.code, result.err) == (0, ""), result.err
    events = [line for line in result.out.splitlines() if line.startswith(("planned:", "denied:"))]
    assert [e.split()[4] for e in events] == ["tap", "put", "say"]
    assert [m["type"] for m in result.spawner.child.requests] == ["observe"]  # no `stopped`, no act
    released(result)
    cleaned_up(result)
