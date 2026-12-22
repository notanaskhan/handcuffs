"""F036 e2e_fake: `hc run --live` with the real BrainServer, a fake spawner and an in-process fake client that
answers `arm` as scripted. Offline; the phrase reader is a fake; nothing is posted (zero `act` on the
wire)."""

import asyncio
import io
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from e2e.support import FakeChild, FakeSpawner, forever, observation_for
from hc.cli import task_body
from hc.cli.live_phrase import Answer
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Text
from hc.session import live_text, tap_watch
from hc.session import run_text as text
from hc.session.run_once import RunSettings
from unit.safety.stage_support import lift_pre_undo_guard


@pytest.fixture(autouse=True)
def _undo_guard_lifted(monkeypatch: pytest.MonkeyPatch) -> None:
    """F062: these Live tests are about other defences; the pre-undo guard has its own tests."""
    lift_pre_undo_guard(monkeypatch, "com.apple.Notes")


THREE = [Text("tap e1\n"), Text('put e7 "bread" at end\n'), Text('say "Added bread."\n')]
HOSTS = frozenset({"com.apple.Terminal"})
ARM_TYPES = ("hello", "observe", "observation", "arm", "disarm", "arm_result")


def client(answer: str | None = "armed", reason: str | None = None, *, caps: tuple[str, ...] = ("stop_tap",),
           tap: str = "ok", types: tuple[str, ...] = ARM_TYPES, stop_after_observe: bool = False,
           lose_tap_after_observe: bool = False, on_arm: str = "answer") -> Any:  # fmt: skip
    """A fake hc-client: answers `arm` (or not), answers `observe`, records every non-heartbeat message."""

    async def run(child: FakeChild) -> int | None:
        child.capabilities, child.tap, child.types = caps, tap, types
        conn = await child.connect()
        observes = 0  # F051: like a real client, every observation gets a newer gen (the brain's gen floor)
        while True:
            try:
                message = await conn.recv(timeout=60)
            except Exception:  # EOF: the brain closed the session
                break
            child.requests.append(message)
            if message["type"] == "arm" and on_arm == "stop":  # hold the answer back; stop meanwhile
                await conn.send({"agent": "agt_session", "id": "msg_stopduringarm", "ts_ns": 1, "v": 1,
                                 "type": "stop", "body": {"source": "gesture"}})  # fmt: skip
            elif message["type"] == "arm" and on_arm == "bad_tap_then_armed":
                await conn.send({"agent": "agt_session", "id": "msg_tapbadbefore1", "ts_ns": 1, "v": 1,
                                 "type": "heartbeat", "body": {"seq": 998, "tap": "unhealthy"}})  # fmt: skip
                await conn.send({"agent": "agt_session", "id": "msg_armresult0002", "ts_ns": 1, "v": 1,
                                 "type": "arm_result", "body": {"reply_to": message["id"], "status": "armed",
                                                                "reason": None}})  # fmt: skip
            elif message["type"] == "arm" and answer is not None:
                await conn.send({"agent": "agt_session", "id": "msg_armresult0001", "ts_ns": 1, "v": 1,
                                 "type": "arm_result", "body": {"reply_to": message["id"], "status": answer,
                                                                "reason": reason}})  # fmt: skip
            elif message["type"] == "act":  # F049: the act is sent; this fake answers it verified
                await conn.send({"agent": message["agent"], "id": "msg_actresult0001", "ts_ns": 1, "v": 1,
                                 "type": "act_result",
                                 "body": {"action_id": message["body"]["action_id"], "status": "verified",
                                          "reason": None, "ax_error": None, "readback": None, "act_us": 1200,
                                          "verify_us": 300, "range": None, "via": None}})  # fmt: skip
            elif message["type"] == "observe":
                await conn.send(observation_for(message, "observation", gen=41 + observes))
                observes += 1
                if lose_tap_after_observe:
                    await conn.send({"agent": "agt_session", "id": "msg_tapgoesbad01", "ts_ns": 1, "v": 1,
                                     "type": "heartbeat",
                                     "body": {"seq": 999, "tap": "unhealthy"}})  # fmt: skip
                if stop_after_observe:
                    await conn.send({"agent": "agt_session", "id": "msg_stopgesture01", "ts_ns": 1, "v": 1,
                                     "type": "stop", "body": {"source": "gesture"}})  # fmt: skip
        await forever()
        return None

    return run


@dataclass
class Run:
    code: int
    out: str
    err: str
    spawner: FakeSpawner
    asked: list[str]

    @property
    def types(self) -> list[str]:
        return [m["type"] for m in self.spawner.child.requests]


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


async def run(short_tmp: Path, tmp_path: Path, client_bin: Path, behaviour: Any, *, live: bool = True,
              answer: Answer = "accepted", private: bool = False,
              on_ask: Callable[[FakeSpawner], None] | None = None,
              arm_sleep: Any = None, limit_s: float = 20) -> Run:  # fmt: skip
    spawner = FakeSpawner(behaviour)
    asked: list[str] = []

    def reader(prompt: str) -> Answer:
        asked.append(prompt)
        if on_ask is not None:
            on_ask(spawner)
        return answer

    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client_bin, spawn=spawner,
                    clock=FakeClock(), base_env={"HOME": "/Users/nobody"}, stdout=io.StringIO(),
                    stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    settings=RunSettings(loop=False,
                                         provider=FakeProvider(THREE), model="fake-model", reply_grace_s=1.0),
                    read_phrase=reader)  # fmt: skip
    if arm_sleep is not None:
        cfg.arm_sleep = arm_sleep
    code = await asyncio.wait_for(run_task(RunArgs("Add bread", "Notes", live, private), cfg), limit_s)
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    return Run(code, out, err, spawner, asked)


def spans(tmp_path: Path) -> list[dict[str, Any]]:
    path = tmp_path / "logs" / "timing-20260101.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def records(out: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in out.splitlines() if line.startswith("{")]


# --- step 1: no --live --------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_live_flag_no_prompt_no_arm(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    result = await run(short_tmp, tmp_path, client_bin, client(), live=False)
    assert (result.code, result.err) == (0, ""), result.err
    assert result.asked == []
    assert result.out.splitlines()[0] == text.header("cli", "Notes")
    assert result.types == ["observe"]
    assert all(r["outcome"] != "allow" or r["event"] == "planned" for r in records(result.out))


# --- step 2: wrong phrase / no terminal / Ctrl-C ------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("answer", "line"), [("wrong", live_text.LIVE_WRONG_PHRASE),
                                               ("no_tty", live_text.LIVE_NEEDS_TTY)])  # fmt: skip
async def test_no_phrase_rehearses_and_says_so(
    short_tmp: Path, tmp_path: Path, client_bin: Path, answer: Answer, line: str
) -> None:
    result = await run(short_tmp, tmp_path, client_bin, client(), answer=answer)
    assert (result.code, result.err) == (0, line + "\n"), result.err
    assert result.asked == [live_text.prompt("cli", "Notes")]
    assert result.out.splitlines()[0] == text.header("cli", "Notes")
    assert result.types == ["observe"]  # no arm ever sent
    assert any(x.startswith("planned:") for x in result.out.splitlines())


@pytest.mark.asyncio
async def test_phrase_is_asked_before_anything_is_spawned(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    seen: list[int] = []
    await run(short_tmp, tmp_path, client_bin, client(), on_ask=lambda s: seen.append(len(s.children)))
    assert seen == [0]


@pytest.mark.asyncio
async def test_ctrl_c_at_the_prompt_exits_130_and_spawns_nothing(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    result = await run(short_tmp, tmp_path, client_bin, client(), answer="interrupted")
    assert (result.code, result.out, result.err) == (130, "", "hc: interrupted.\n")
    assert result.spawner.children == []


# --- step 3: the phrase, then arm ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_correct_phrase_arms_header_live_sends_the_act_disarm_quit_before_eof(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    result = await run(short_tmp, tmp_path, client_bin, client())
    assert (result.code, result.err) == (0, ""), result.err
    assert result.out.splitlines()[0] == live_text.header("cli", "Notes")
    # F049: arm after hello, before observe; the allowed act is sent once, then disarm{quit} before EOF.
    # F051: every act comes right after its own step observe.
    types = result.types
    steps = types[2:-1]
    assert types[:2] == ["arm", "observe"] and types[-1] == "disarm" and steps
    assert steps == ["observe", "act"] * (len(steps) // 2)
    requests = result.spawner.child.requests
    arm = next(m for m in requests if m["type"] == "arm")
    acts = [m for m in requests if m["type"] == "act"]
    assert len({a["body"]["action_id"] for a in acts}) == len(acts)  # each act once
    for act in acts:
        assert act["body"]["arm_id"] == arm["id"] and act["body"]["expires_ns"] > act["ts_ns"]
    assert requests[-1]["body"] == {"reason": "quit"}
    rows = records(result.out)
    assert rows and all(r["outcome"] != "rehearse" for r in rows if "outcome" in r)
    lines = result.out.splitlines()
    assert not any(line.startswith(("planned:", "ready:")) for line in lines)
    assert (
        sum(line.startswith("acting:") for line in lines)
        == len(acts)
        == lines.count("result: done (checked)")
    )
    arm = [s for s in spans(tmp_path) if s["span"] == "arm"]
    assert [(s["agent"], s["outcome"], s["app"]) for s in arm] == [
        ("agt_session", "armed", "com.apple.Notes")
    ]


@pytest.mark.asyncio
async def test_private_live_header(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    result = await run(short_tmp, tmp_path, client_bin, client(), private=True)
    assert result.out.splitlines()[0] == live_text.header("cli", "Notes", private=True)
    assert "Private: only Notes" in result.out.splitlines()[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reason", "line"),
    [("stop_tap_unhealthy", tap_watch.TAP_UNHEALTHY), ("secure_input", live_text.LIVE_SECURE_INPUT),
     ("not_trusted", live_text.LIVE_NOT_TRUSTED), ("unavailable", live_text.LIVE_UNAVAILABLE),
     ("stopped", live_text.LIVE_UNAVAILABLE)],
)  # fmt: skip
async def test_each_client_refusal_prints_fixed_text_and_rehearses(
    short_tmp: Path, tmp_path: Path, client_bin: Path, reason: str, line: str
) -> None:
    result = await run(short_tmp, tmp_path, client_bin, client("refused", reason))
    assert (result.code, result.err) == (0, line + "\n"), result.err
    assert result.out.splitlines()[0] == text.header("cli", "Notes")
    assert result.types == ["arm", "observe"]  # the client refused: no disarm owed
    assert all(r["outcome"] in ("rehearse", "deny") for r in records(result.out))
    arm = [s for s in spans(tmp_path) if s["span"] == "arm"]
    assert [s["outcome"] for s in arm] == ["refused"]


@pytest.mark.asyncio
async def test_no_answer_times_out_and_owes_a_disarm(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    result = await run(short_tmp, tmp_path, client_bin, client(None))
    assert (result.code, result.err) == (0, live_text.LIVE_NO_ANSWER + "\n"), result.err
    assert result.out.splitlines()[0] == text.header("cli", "Notes")
    assert result.types[:1] == ["arm"] and "disarm" in result.types
    assert next(m for m in result.spawner.child.requests if m["type"] == "disarm")["body"] == {
        "reason": "error"
    }


@pytest.mark.asyncio
async def test_peer_without_arm_result_gets_no_arm(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    result = await run(short_tmp, tmp_path, client_bin, client(types=("hello", "observe", "observation")))
    assert (result.code, result.err) == (0, live_text.LIVE_UNAVAILABLE + "\n"), result.err
    assert result.types == ["observe"]


@pytest.mark.asyncio
async def test_brain_tap_refusal_sends_no_arm(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    """The hello has no `stop_tap` (absent): TapWatch refuses before anything is sent. The heartbeat-driven
    unhealthy case is covered in tests/unit/session/test_live_arm.py (no race with the arm here)."""
    result = await run(short_tmp, tmp_path, client_bin, client(caps=(), tap="absent"))
    assert (result.code, result.err) == (0, tap_watch.NO_TAP + "\n"), result.err
    assert "arm" not in result.types
    assert result.out.splitlines()[0] == text.header("cli", "Notes")


# --- stop while Live ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_stop_while_live_disarms_with_stop(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    result = await run(short_tmp, tmp_path, client_bin, client(stop_after_observe=True))
    assert result.code == text.EXIT_STOPPED, (result.code, result.err)
    disarms = [m["body"]["reason"] for m in result.spawner.child.requests if m["type"] == "disarm"]
    assert disarms == ["stop"]
    assert "act" not in result.types


@pytest.mark.asyncio
async def test_tap_lost_while_live_stops_and_disarms(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    """F035 + F036: TapWatch reads the run's LiveState; a non-ok heartbeat while Live stops the run."""
    result = await run(short_tmp, tmp_path, client_bin, client(lose_tap_after_observe=True))
    assert result.code == text.EXIT_STOPPED, (result.code, result.err)
    disarms = [m["body"]["reason"] for m in result.spawner.child.requests if m["type"] == "disarm"]
    assert disarms == ["stop"] and "act" not in result.types


@pytest.mark.asyncio
async def test_a_lost_tap_in_rehearsal_only_reports(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    result = await run(short_tmp, tmp_path, client_bin, client(lose_tap_after_observe=True), live=False)
    assert (result.code, result.err) == (0, ""), result.err


async def never(_: float) -> None:
    """An arm/disarm deadline that never fires: only ArmExchange.on_stop (the stop hook) can end the wait."""
    await asyncio.Event().wait()


@pytest.mark.asyncio
async def test_a_stop_during_the_arm_wait_ends_it_at_once(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    """Mutant (e): the stop hook is installed before arming, so a stop while the client holds its answer
    ends the wait at once (here the deadline never fires) and owes exactly one disarm{stop}."""
    result = await run(short_tmp, tmp_path, client_bin, client(on_arm="stop"), arm_sleep=never, limit_s=5)
    assert result.code == text.EXIT_STOPPED, (result.code, result.err)
    disarms = [m["body"]["reason"] for m in result.spawner.child.requests if m["type"] == "disarm"]
    assert disarms == ["stop"]
    assert result.types == ["arm", "stopped", "disarm"]  # the Router's reply to the stop, then the disarm
    assert live_text.header("cli", "Notes") not in result.out


@pytest.mark.asyncio
async def test_a_crash_in_the_body_while_live_disarms_with_error(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutant (d-error): an exception out of the turn while armed owes the client disarm{error} before EOF."""

    async def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("turn crashed")

    monkeypatch.setattr(task_body, "run_turn", boom)  # F101: the turn runs through task_body.run_one
    spawners: list[FakeSpawner] = []
    with pytest.raises(RuntimeError, match="turn crashed"):
        await run(short_tmp, tmp_path, client_bin, client(), on_ask=spawners.append)
    child = spawners[0].child
    assert [m["type"] for m in child.requests] == ["arm", "disarm"]
    assert child.requests[-1]["body"] == {"reason": "error"}


@pytest.mark.asyncio
async def test_no_live_header_when_the_tap_check_stops_the_run_right_after_arming(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    """A heartbeat said `unhealthy` during the wait (recorded, not yet Live); the client then armed. The
    tap check right after arming stops the run, and the header never says Live."""
    result = await run(short_tmp, tmp_path, client_bin, client(on_arm="bad_tap_then_armed"))
    assert result.code == text.EXIT_STOPPED, (result.code, result.err)
    assert not any(line == live_text.header("cli", "Notes") for line in result.out.splitlines())
    disarms = [m["body"]["reason"] for m in result.spawner.child.requests if m["type"] == "disarm"]
    assert disarms == ["stop"]
