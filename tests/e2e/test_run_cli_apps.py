"""F191 e2e_fake (steps 7, 8, 9): `hc run` with a client that lists `apps_result`. Rehearsal sends exactly one
`apps` and zero `act`; Private mode sends none; the canary names and bundle ids never reach stdout, stderr,
the timing log, a span, the decision record or any provider request (planner and decisions). Offline."""

import asyncio
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from e2e.apps_client import CANARY, CANARY_ID, Spy, spawner
from e2e.support import FakeSpawner
from e2e.test_run_cli import HOSTS, client_bin
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import Text
from hc.session.run_once import RunSettings

__all__ = ["client_bin"]


@dataclass
class Run:
    code: int
    out: str
    err: str
    spawner: FakeSpawner
    planner: Spy
    decisions: Spy
    logs: str


async def go(short_tmp: Path, tmp_path: Path, client: Path, *, private: bool = False) -> Run:
    spawn, planner, decisions = spawner(), Spy([Text('say "hi"\n')]), Spy([])
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client, spawn=spawn,
                    clock=FakeClock(), base_env={"HOME": "/Users/nobody"}, stdout=io.StringIO(),
                    stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    settings=RunSettings(loop=False, provider=planner, model="fake-model", reply_grace_s=1.0,
                                         decisions_provider=decisions, decisions_model="fake"))  # fmt: skip
    code = await asyncio.wait_for(run_task(RunArgs("Say hi", "Notes", False, private), cfg), 20)
    files = sorted((tmp_path / "logs").glob("*"))
    logs = "".join(p.read_text(encoding="utf-8") for p in files if p.is_file())
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    return Run(code, out, err, spawn, planner, decisions, logs)


def wire_types(run: Run) -> list[str]:
    return [m["type"] for m in run.spawner.child.requests]


def spans(run: Run) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in run.logs.splitlines()]
    return [row for row in rows if "span" in row]  # web-act: the steps log sits beside the timing log


@pytest.mark.asyncio
async def test_rehearsal_sends_apps_and_no_act(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    run = await go(short_tmp, tmp_path, client_bin)
    assert run.code == 0, run.err
    assert wire_types(run).count("apps") == 1 and "act" not in wire_types(run)
    assert wire_types(run).index("apps") < wire_types(run).index("observe")
    (request,) = [m for m in run.spawner.child.requests if m["type"] == "apps"]
    assert request["agent"] == "agt_cli" and request["body"] == {"private_app": None}


@pytest.mark.asyncio
async def test_private_run_sends_no_apps(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    run = await go(short_tmp, tmp_path, client_bin, private=True)
    assert run.code == 0, run.err
    assert "apps" not in wire_types(run) and "act" not in wire_types(run)
    assert not [s for s in spans(run) if s["span"] == "apps"]


@pytest.mark.asyncio
async def test_names_never_logged(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    run = await go(short_tmp, tmp_path, client_bin)
    assert run.code == 0, run.err
    assert run.planner.requests  # the planner was asked; nothing of the catalog went with it
    for where, text in (("stdout", run.out), ("stderr", run.err), ("timing log", run.logs),
                        ("planner", run.planner.bodies()),
                        ("decisions", run.decisions.bodies())):  # fmt: skip
        assert CANARY not in text and CANARY_ID not in text, where
    (span,) = [s for s in spans(run) if s["span"] == "apps"]
    assert (span["apps"], span["outcome"], span["truncated"]) == (5, "listed", False)
