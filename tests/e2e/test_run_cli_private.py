"""F042 e2e_fake: `hc run --private` with the real BrainServer, a fake spawner and an in-process FakeClient.
The header says Private, the child gets HC_PRIVATE_APP from the session (never from the parent's env), the
observe on the wire carries private_app, and no warm-up runs. Offline; nothing is posted."""

import asyncio
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from e2e.support import FakeSpawner
from e2e.test_run_cli import THREE, cleaned_up, client_bin, recorder, released
from hc.cli import run_cmd
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider
from hc.session import live_text
from hc.session import run_text as text
from hc.session.run_once import RunSettings

__all__ = ["client_bin"]  # the fixture, re-exported for this module's tests

PARENT_ENV = {"HOME": "/Users/nobody", "HC_PRIVATE_APP": "com.apple.Safari"}
HOSTS = frozenset({"com.apple.Terminal"})


class Pool:
    """A spy pool: counts warm-ups and opens nothing."""

    def __init__(self) -> None:
        self.warms: list[str] = []

    def warm(self, job: str, **_: Any) -> None:
        self.warms.append(job)

    async def aclose(self) -> None:
        return None


@dataclass
class Run:
    code: int
    out: str
    err: str
    spawner: FakeSpawner
    cfg: RunConfig
    sessions: list[Any]
    pool: Pool


async def go(short_tmp: Path, tmp_path: Path, client: Path, monkeypatch: pytest.MonkeyPatch, *,
             private: bool, live: bool = False, hosts: frozenset[str] = HOSTS) -> Run:  # fmt: skip
    spawner, sessions, pool = FakeSpawner(recorder), [], Pool()
    real = run_cmd.build_session

    def spy(**kw: Any) -> Any:
        kw["pool"] = pool
        got = real(**kw)
        sessions.append(got)
        return got

    monkeypatch.setattr(run_cmd, "build_session", spy)
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client, spawn=spawner,
                    clock=FakeClock(), base_env=dict(PARENT_ENV), stdout=io.StringIO(), stderr=io.StringIO(),
                    hello_timeout_s=2.0, host=lambda: hosts, language=lambda: "en",
                    settings=RunSettings(provider=FakeProvider(THREE), model="fake-model",
                                         reply_grace_s=1.0))  # fmt: skip
    code = await asyncio.wait_for(run_task(RunArgs("Add bread", "Notes", live, private), cfg), 20)
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    return Run(code, out, err, spawner, cfg, sessions, pool)


@pytest.mark.asyncio
async def test_private_run_header_env_wire_and_no_warm_up(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await go(short_tmp, tmp_path, client_bin, monkeypatch, private=True)
    assert (result.code, result.err) == (0, ""), result.err
    lines = result.out.splitlines()
    assert lines[0] == text.header("cli", "Notes", private=True)
    assert lines[0] == "hc run · Rehearsal: nothing is posted · Private: only Notes · [cli · Notes]"
    child = result.spawner.child
    assert child.env["HC_PRIVATE_APP"] == "com.apple.Notes"  # the session's, not the parent's Safari
    assert [m["type"] for m in child.requests] == ["observe"]  # zero act messages
    assert child.requests[0]["body"]["private_app"] == "com.apple.Notes"
    assert result.pool.warms == []
    events = [line for line in lines if line.startswith(("planned:", "denied:"))]
    assert [e.split()[4] for e in events] == ["tap", "put", "say"]
    assert "deny.private_mode" not in result.out
    (session,) = result.sessions
    assert session.private_app == "com.apple.Notes"
    released(result)  # type: ignore[arg-type]
    cleaned_up(result)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_without_private_nothing_changes(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await go(short_tmp, tmp_path, client_bin, monkeypatch, private=False)
    assert (result.code, result.err) == (0, ""), result.err
    header = result.out.splitlines()[0]
    assert header == text.header("cli", "Notes") == "hc run · Rehearsal: nothing is posted · [cli · Notes]"
    child = result.spawner.child
    assert "HC_PRIVATE_APP" not in child.env  # the parent's value is never copied
    assert child.requests[0]["body"]["private_app"] is None
    assert result.pool.warms == ["planner", "decisions"]


@pytest.mark.asyncio
async def test_private_live_without_a_terminal_rehearses_privately(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F036: --live with no terminal (stderr here is a StringIO) never arms; Private still holds."""
    result = await go(short_tmp, tmp_path, client_bin, monkeypatch, private=True, live=True)
    assert (result.code, result.err) == (0, live_text.LIVE_NEEDS_TTY + "\n"), result.err
    assert result.out.splitlines()[0] == text.header("cli", "Notes", private=True)
    assert [m["type"] for m in result.spawner.child.requests] == ["observe"]  # no arm, zero acts


@pytest.mark.asyncio
async def test_private_self_target_is_still_exit_8(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await go(short_tmp, tmp_path, client_bin, monkeypatch, private=True,
                      hosts=frozenset({"com.apple.Notes"}))  # fmt: skip
    assert (result.code, result.out, result.err) == (text.EXIT_SELF, "", text.SELF_TARGET + "\n")
    assert result.spawner.children == []
