"""F063 e2e (docs/sprints/F063.md T17, Rev 2 V6): `hc run --live` with the real BrainServer, a fake spawner
and an in-process fake client that keeps the field's text. The task types " more" at the end of the note;
after the turn the run offers undo on its prompter (a scripted fake here); `undo` sends one
`replace_range` act with a ticket, the fake client applies it, and the run prints the `undone:` line.
Offline; nothing is posted."""

import asyncio
import copy
import io
from pathlib import Path
from typing import Any

import pytest

from e2e.support import FakeChild, FakeSpawner, forever, observation_for
from e2e.test_run_cli_live import ARM_TYPES, HOSTS
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Text
from hc.session import run_text as text
from hc.session.run_once import RunSettings
from unit.session.support import ScriptedPrompter

START = "handcuffs-spike note"  # protocol/fixtures/valid/observation.json, e7 (focused AXTextArea)
PUT = [Text('put e7 " more" at end\n')]


def editing_client(state: dict[str, Any], *, stop_on_offer: bool = False) -> Any:
    """A fake hc-client that applies inserts and range replaces to e7's value, proving each insert's range."""

    async def run(child: FakeChild) -> int | None:
        child.capabilities, child.tap, child.types = ("stop_tap",), "ok", ARM_TYPES
        conn = await child.connect()
        observes = 0
        while True:
            try:
                message = await conn.recv(timeout=60)
            except Exception:
                break
            child.requests.append(message)
            kind = message["type"]
            if kind == "arm":
                await conn.send({"agent": "agt_session", "id": "msg_armresult0001", "ts_ns": 1, "v": 1,
                                 "type": "arm_result", "body": {"reply_to": message["id"], "status": "armed",
                                                                "reason": None}})  # fmt: skip
            elif kind == "observe":
                reply = observation_for(message, "observation", gen=41 + observes)
                observes += 1
                elements = copy.deepcopy(reply["body"]["elements"])
                for e in elements:
                    if e["ref"] == "e7":
                        e["value"] = state["value"]
                reply["body"]["elements"] = elements
                await conn.send(reply)
            elif kind == "act":
                args, rng = message["body"]["args"], None
                units = state["value"].encode("utf-16-le")
                if args["op"] == "insert":
                    rng = {"location": len(units) // 2, "length": len(args["text"].encode("utf-16-le")) // 2}
                    state["value"] += args["text"]
                elif args["op"] == "replace_range":
                    lo, n = args["location"] * 2, args["length"] * 2
                    assert units[lo : lo + n].decode("utf-16-le") == args["expect"]
                    state["value"] = (units[:lo] + args["text"].encode("utf-16-le") + units[lo + n :]).decode(
                        "utf-16-le"
                    )
                await conn.send({"agent": message["agent"], "id": "msg_actresult0001", "ts_ns": 1, "v": 1,
                                 "type": "act_result",
                                 "body": {"action_id": message["body"]["action_id"], "status": "verified",
                                          "reason": None, "ax_error": None, "readback": None, "act_us": 1200,
                                          "verify_us": 300, "range": rng}})  # fmt: skip
        await forever()
        return None

    return run


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


async def run(short_tmp: Path, tmp_path: Path, client_bin: Path, answers: list[object], *,
              live: bool = True) -> tuple[int, str, list[dict[str, Any]], ScriptedPrompter,
                                          dict[str, Any]]:  # fmt: skip
    state = {"value": START}
    spawner = FakeSpawner(editing_client(state))
    prompter = ScriptedPrompter(answers)
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client_bin, spawn=spawner,
                    clock=FakeClock(), base_env={"HOME": "/Users/nobody"}, stdout=io.StringIO(),
                    stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    settings=RunSettings(provider=FakeProvider(PUT), model="fake-model", reply_grace_s=1.0),
                    read_phrase=lambda _prompt: "accepted", prompter=prompter)  # fmt: skip
    code = await asyncio.wait_for(run_task(RunArgs("Add more", "Notes", live, False), cfg), 20)
    acts = [m for m in spawner.child.requests if m["type"] == "act"]
    return code, cfg.stdout.getvalue(), acts, prompter, state  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_undo_after_a_live_insert_restores_the_field(short_tmp: Path, tmp_path: Path,
                                                         client_bin: Path) -> None:  # fmt: skip
    code, out, acts, prompter, state = await run(short_tmp, tmp_path, client_bin, [b"undo\n"])
    assert code == 0, out
    assert [a["body"]["args"]["op"] for a in acts] == ["insert", "replace_range"]
    undo_act = acts[1]["body"]
    assert undo_act["args"] == {"op": "replace_range", "text": "", "location": 20, "length": 5,
                                "expect": " more"}  # fmt: skip
    assert len(undo_act["ticket"]) == 64 and undo_act["arm_id"] == acts[0]["body"]["arm_id"]
    assert state["value"] == START
    assert f"{text.who('cli', 'Notes')} undone: removed the 5 characters it typed" in out.splitlines()
    assert len(prompter.shown) == 1 and " more" not in prompter.shown[0]


@pytest.mark.asyncio
async def test_return_alone_finishes_without_an_undo(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    code, _, acts, prompter, state = await run(short_tmp, tmp_path, client_bin, [b"\n"])
    assert code == 0 and len(acts) == 1 and state["value"] == START + " more" and len(prompter.shown) == 1


@pytest.mark.asyncio
async def test_rehearsal_never_offers(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    code, _, acts, prompter, _ = await run(short_tmp, tmp_path, client_bin, [b"undo\n"], live=False)
    assert code == 0 and acts == [] and prompter.shown == []
