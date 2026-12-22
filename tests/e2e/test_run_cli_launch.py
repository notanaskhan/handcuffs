"""F192 e2e_fake (§ 3.2 rows 9 and 10, Rev 1 R9): `hc run` with a client that lists apps. An ambiguous launch
prints the catalog question on stdout and nowhere else: the canary names and every candidate bundle id stay
out of stderr, the timing log, spans, decision records, Python logging and every provider request. Armed Live
(`--live`): `launch "Google Chrome"` sends one act whose bundle id is exactly `com.google.Chrome`. Offline."""

import asyncio
import io
import json
import logging
from pathlib import Path
from typing import Any

import pytest

from e2e.apps_client import Spy
from e2e.support import FakeChild, FakeSpawner, forever, observation_for
from e2e.test_run_cli import HOSTS
from e2e.test_run_cli_live import ARM_TYPES
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Text
from hc.session.run_once import RunSettings
from unit.safety.stage_support import lift_pre_undo_guard

NAME = "ZQXCANARY UNO"  # the catalog's spelling; the planner writes it in lower case
APPS = [
    {"bundle_id": "dev.canary.one", "name": NAME, "pids": [], "installed": True},
    {"bundle_id": "dev.canary.two", "name": NAME, "pids": [701], "installed": True},
    {"bundle_id": "com.google.Chrome", "name": "Google Chrome", "pids": [612], "installed": True},
    {"bundle_id": "com.apple.Notes", "name": "Notes", "pids": [4242], "installed": True},
]
TYPES = (*ARM_TYPES, "apps", "apps_result", "act", "act_result")


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


def listing(message: dict[str, Any]) -> dict[str, Any]:
    return {"agent": message["agent"], "id": "msg_0061appsresult", "ts_ns": 1, "type": "apps_result", "v": 1,
            "body": {"apps": APPS, "reason": None, "reply_to": message["id"], "status": "listed",
                     "truncated": False}}  # fmt: skip


def client() -> Any:
    async def run(child: FakeChild) -> int | None:
        child.capabilities, child.tap, child.types = ("stop_tap",), "ok", TYPES
        conn = await child.connect()
        observes = 0
        while True:
            try:
                message = await conn.recv(timeout=60)
            except Exception:
                break
            child.requests.append(message)
            if message["type"] == "apps":
                await conn.send(listing(message))
            elif message["type"] == "arm":
                await conn.send({"agent": "agt_session", "id": "msg_armresult0001", "ts_ns": 1, "v": 1,
                                 "type": "arm_result", "body": {"reply_to": message["id"], "status": "armed",
                                                                "reason": None}})  # fmt: skip
            elif message["type"] == "act":
                await conn.send({"agent": message["agent"], "id": "msg_actresult0001", "ts_ns": 1, "v": 1,
                                 "type": "act_result",
                                 "body": {"action_id": message["body"]["action_id"], "status": "verified",
                                          "reason": None, "ax_error": None, "readback": None, "act_us": 1200,
                                          "verify_us": 300, "range": None, "via": None}})  # fmt: skip
            elif message["type"] == "observe":  # F193: answered as the app it names (the task follows it)
                await conn.send(observation_for(message, "observation", gen=41 + observes,
                                                app=_app(message["body"]["app"]["bundle_id"])))  # fmt: skip
                observes += 1
        await forever()
        return None

    return run


def _app(bundle_id: str) -> dict[str, Any]:
    entry = next(a for a in APPS if a["bundle_id"] == bundle_id)
    return {"bundle_id": bundle_id, "pid": entry["pids"][0], "name": entry["name"]}


class Then(Spy):
    """F193: the planner answers the first request with the script, every later one with nothing (done)."""

    def stream(self, request: Any) -> Any:
        if self.requests:
            self.requests.append(request)
            return FakeProvider([]).stream(request)
        return super().stream(request)


async def go(short_tmp: Path, tmp_path: Path, client_bin: Path, line: str, *, live: bool = False) -> Any:
    spawn, planner, decisions = FakeSpawner(client()), Then([Text(line + "\n")]), Spy([])
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client_bin, spawn=spawn,
                    clock=FakeClock(), base_env={"HOME": "/Users/nobody"}, stdout=io.StringIO(),
                    stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    settings=RunSettings(loop=False, provider=planner, model="fake-model", reply_grace_s=1.0,
                                         decisions_provider=decisions, decisions_model="fake"),
                    read_phrase=lambda _prompt: "accepted")  # fmt: skip
    code = await asyncio.wait_for(run_task(RunArgs("Open the canary app", "Notes", live, False), cfg), 20)
    files = sorted((tmp_path / "logs").glob("*"))
    logs = "".join(p.read_text(encoding="utf-8") for p in files if p.is_file())
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    return code, out, err, logs, spawn, planner, decisions


@pytest.mark.asyncio
async def test_catalog_names_only_in_the_question(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                                  caplog: pytest.LogCaptureFixture) -> None:  # fmt: skip
    caplog.set_level(logging.DEBUG)
    code, out, err, logs, spawn, planner, decisions = await go(short_tmp, tmp_path, client_bin,
                                                               'launch "zqxcanary uno"')  # fmt: skip
    assert code == 0, err
    question = [line for line in out.splitlines() if "Which app did you mean" in line]
    assert question == [f'[cli · Notes] Which app did you mean: "{NAME}" (dev.canary.one), "{NAME}" '
                        "(dev.canary.two)?"]  # fmt: skip
    rest = "\n".join(line for line in out.splitlines() if line not in question)
    for canary in (NAME, "dev.canary.one", "dev.canary.two", "com.google.Chrome"):
        for where, text in (("stdout outside the question", rest), ("stderr", err), ("timing log", logs),
                            ("python logging", caplog.text), ("planner", planner.bodies()),
                            ("decisions", decisions.bodies())):  # fmt: skip
            assert canary not in text, (canary, where)
    records = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    (launch,) = [r for r in records if r.get("verb") == "launch"]
    assert launch["launch_bundle_id"] is None and launch["rule_ids"] == ["launch.ambiguous"]
    assert "act" not in [m["type"] for m in spawn.child.requests]


@pytest.mark.asyncio
async def test_live_launch_sends_the_exact_id(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    lift_pre_undo_guard(monkeypatch, "com.apple.Notes")
    code, out, err, _logs, spawn, planner, _ = await go(short_tmp, tmp_path, client_bin,
                                                        'launch "Google Chrome"', live=True)  # fmt: skip
    assert code == 0, err
    acts = [m for m in spawn.child.requests if m["type"] == "act"]
    assert len(acts) == 1
    body = acts[0]["body"]
    assert body["args"] == {"op": "launch", "bundle_id": "com.google.Chrome"}
    assert body["app"]["bundle_id"] == "com.google.Chrome"
    assert '[cli · Notes] opened "Google Chrome" (com.google.Chrome)' in out.splitlines()
    observes = [m["body"]["app"]["bundle_id"] for m in spawn.child.requests if m["type"] == "observe"]
    assert observes[-1] == "com.google.Chrome"  # F193: the task followed the app
    assert "now in Google Chrome (com.google.Chrome)" in planner.requests[1].prompt
