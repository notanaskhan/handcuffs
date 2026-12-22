"""F049 e2e (contract § 4 step 2, evaluator MEDIUM 4): `hc run --live` with the real BrainServer, a fake
spawner and an in-process fake client. The act on the wire carries the arm id, `expires_ns` exactly 2 s after
its mint, and the judged focus; Rehearsal sends zero acts; a test-build client is refused with a fixed line;
a client that stops heartbeating ends the Live run. Offline; nothing is posted."""

import asyncio
import io
from pathlib import Path
from typing import Any

import pytest

from e2e.support import FakeChild, FakeSpawner
from e2e.test_run_cli_live import ARM_TYPES, HOSTS, Run, client
from hc.cli.link import TEST_CLIENT_REFUSED
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Text
from hc.safety.tickets import TICKET_TTL_NS
from hc.session.run_once import RunSettings
from unit.safety.stage_support import lift_pre_undo_guard


@pytest.fixture(autouse=True)
def _undo_guard_lifted(monkeypatch: pytest.MonkeyPatch) -> None:
    """F062: these Live tests are about other defences; the pre-undo guard has its own tests."""
    lift_pre_undo_guard(monkeypatch, "com.apple.Notes")


PUT = [Text('put e7 "bread" at end\n')]


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


FOCUSED_E7 = "fp_0123456789abcdef"  # protocol/fixtures/valid/observation.json: e7 is the focused row


async def run_lines(short_tmp: Path, tmp_path: Path, client_bin: Path, behaviour: Any, script: list[Any], *,
                    live: bool = True, limit_s: float = 20) -> Run:  # fmt: skip
    spawner = FakeSpawner(behaviour)
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client_bin, spawn=spawner,
                    clock=FakeClock(), base_env={"HOME": "/Users/nobody"}, stdout=io.StringIO(),
                    stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    settings=RunSettings(loop=False, provider=FakeProvider(script), model="fake-model",
                                         reply_grace_s=1.0),
                    read_phrase=lambda _prompt: "accepted")  # fmt: skip
    code = await asyncio.wait_for(run_task(RunArgs("Add bread", "Notes", live, False), cfg), limit_s)
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    return Run(code, out, err, spawner, [])


def acts(result: Run) -> list[dict[str, Any]]:
    return [m for m in result.spawner.child.requests if m["type"] == "act"]


@pytest.mark.asyncio
async def test_the_act_carries_the_arm_id_an_exact_2s_expiry_and_the_judged_focus(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    result = await run_lines(short_tmp, tmp_path, client_bin, client(), PUT)
    assert result.code == 0, result.err
    arm = next(m for m in result.spawner.child.requests if m["type"] == "arm")
    [act] = acts(result)
    body = act["body"]
    assert body["arm_id"] == arm["id"]
    assert body["expires_ns"] == act["ts_ns"] + TICKET_TTL_NS  # minted and sent at one clock reading
    assert body["focus_fp"] == FOCUSED_E7 and body["args"] == {"op": "insert", "text": "bread", "at": "end"}


@pytest.mark.asyncio
async def test_rehearsal_sends_zero_acts(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    result = await run_lines(short_tmp, tmp_path, client_bin, client(), PUT, live=False)
    assert result.code == 0, result.err
    assert acts(result) == [] and "arm" not in result.types
    assert not any(line.startswith(("acting:", "result:")) for line in result.out.splitlines())


def harness_client() -> Any:
    """A client that announces `test_harness` (a harness build); the brain must refuse its hello."""

    async def run(child: FakeChild) -> int | None:
        child.capabilities = ("stop_tap", "test_harness")
        try:
            await child.connect()
        except Exception:  # hello_err: the session never starts
            return 1
        return None

    return run


@pytest.mark.asyncio
async def test_a_test_build_client_is_refused_with_the_fixed_line(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    result = await run_lines(short_tmp, tmp_path, client_bin, harness_client(), PUT)
    assert TEST_CLIENT_REFUSED + "\n" in result.err
    assert result.code != 0 and acts(result) == []


def silent_after_arm() -> Any:
    """Answers `arm` armed, then never heartbeats or answers again (F033: 1 s silence is a lost peer)."""

    async def run(child: FakeChild) -> int | None:
        child.heartbeats = False
        child.capabilities, child.tap, child.types = ("stop_tap",), "ok", ARM_TYPES
        conn = await child.connect()
        while True:
            try:
                message = await conn.recv(timeout=60)
            except Exception:  # the brain closed the session
                return None
            child.requests.append(message)
            if message["type"] == "arm":
                await conn.send({"agent": "agt_session", "id": "msg_armresult0001", "ts_ns": 1, "v": 1,
                                 "type": "arm_result", "body": {"reply_to": message["id"], "status": "armed",
                                                                "reason": None}})  # fmt: skip

    return run


@pytest.mark.timing  # a real 1 s heartbeat window
@pytest.mark.asyncio
async def test_heartbeat_gap_ends_live(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    result = await run_lines(short_tmp, tmp_path, client_bin, silent_after_arm(), PUT, limit_s=30)
    assert "arm" in result.types
    assert result.code != 0  # the run ended on the lost peer, not with a done act
    assert "result: done (checked)" not in result.out
