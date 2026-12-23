"""F057 e2e (docs/sprints/F057.md § 4.3 E1 to E4): `hc run --live` with `tap`, the real BrainServer, a fake
spawner and an in-process fake client that answers `act` with a scripted status. The tap becomes one `press`
act after its step observe; confirm classes (send/delete, F137 grants in a sheet) still need a Yes; Rehearsal
sends none. Offline; nothing is posted."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from e2e.support import FakeChild, forever, observation_for
from e2e.test_run_cli_live_confirm import TYPES, Client, live, typing
from hc.providers.fake import Text
from hc.session import run_text as text

# ADR 0067: the relaxed classes (delete, quit, high-risk apps) are the asking action here: [asks] on.
pytestmark = [pytest.mark.asyncio, pytest.mark.asks_on]
NEW_NOTE = "fp_00000000000000a1"  # protocol/fixtures/valid/observation.json: e1, AXButton "New Note"


@dataclass
class PressClient(Client):
    """`Client`, but `act` is answered with `status`/`reason`; `extra` elements join every observation."""

    app: str = "com.apple.Notes"  # a native app with a UI language, so labels are judged (not label.unknown)
    status: str = "verified"
    reason: str | None = None
    extra: tuple[dict[str, Any], ...] = ()

    async def __call__(self, child: FakeChild) -> int | None:
        child.capabilities, child.tap, child.types = ("stop_tap",), "ok", TYPES
        self.conn = conn = await child.connect()
        while True:
            try:
                message = await conn.recv(timeout=60)
            except Exception:
                break
            self.seen.append(message)
            if message["type"] == "arm":
                await conn.send({"agent": "agt_session", "id": "msg_armresult0001", "ts_ns": 1, "v": 1,
                                 "type": "arm_result", "body": {"reply_to": message["id"], "status": self.arm,
                                                                "reason": None}})  # fmt: skip
            elif message["type"] == "observe":
                app = {"bundle_id": self.app, "name": "App", "pid": 4242}
                reply = observation_for(message, "observation", app=app, gen=41 + self.observes)
                base = reply["body"]["elements"][0]
                reply["body"]["elements"] += [{**base, **e} for e in self.extra]
                self.observes += 1
                await conn.send(reply)
            elif message["type"] == "act":
                await conn.send({"agent": message["agent"], "id": "msg_actresult0001", "ts_ns": 1, "v": 1,
                                 "type": "act_result",
                                 "body": {"action_id": message["body"]["action_id"], "status": self.status,
                                          "reason": self.reason, "ax_error": None, "readback": None,
                                          "act_us": 900, "verify_us": 4000, "range": None,
                                          "via": None}})  # fmt: skip
        await forever()
        return None


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


TAP = [Text("tap e1\n")]


# E1: one press act, after its step observe; verified -> done (checked)
async def test_tap_is_one_press_act_after_a_step_observe(short_tmp: Path, tmp_path: Path,
                                                         client_bin: Path) -> None:  # fmt: skip
    fake = PressClient()
    run = await live(short_tmp, tmp_path, client_bin, None, script=TAP, client=fake)
    assert run.code == text.EXIT_OK, run.err
    [act] = run.acts()
    assert act["body"]["args"] == {"op": "press"}
    assert act["body"]["target"] == {"ref": "e1", "fingerprint": NEW_NOTE}
    assert act["body"]["focus_fp"] is None and act["agent"] == "agt_cli"  # the agent id flows
    seen = run.client.seen
    at = seen.index(act)
    step = [m for m in seen[:at] if m["type"] == "observe"]
    assert len(step) == 2 and step[-1]["body"]["step"] is True and step[0]["body"]["step"] is False
    lines = run.out.splitlines()
    acting = next(i for i, x in enumerate(lines) if x.startswith("acting:"))
    assert "result: done (checked)" in lines[acting:]


# E2: no_effect and unverifiable end the turn with their fixed lines; F067: then the run re-plans
@pytest.mark.parametrize(("status", "reason", "line"), [
    ("failed", "no_effect", "result: not done (no_effect)"),
    ("unverifiable", None, "result: may have happened (couldn't check)"),
])  # fmt: skip
async def test_a_press_that_isnt_verified_ends_the_turn(
    short_tmp: Path, tmp_path: Path, client_bin: Path, status: str, reason: str | None, line: str
) -> None:
    fake = PressClient(status=status, reason=reason)
    run = await live(short_tmp, tmp_path, client_bin, None, script=[Text("tap e1\n"), Text("tap e1\n")],
                     client=fake)  # fmt: skip
    assert run.code == text.EXIT_OK, run.err  # F067: the run re-plans (an empty turn), never resends
    assert len(run.acts()) == 1  # the second tap is never sent
    assert sum(x == line for x in run.out.splitlines()) == 1
    assert "readback" not in run.out


DELETE = {"ref": "e5", "label": "Delete", "fingerprint": "fp_00000000000000e5"}
# policy 2026-12-23 (docs/policy.md): "Allow" in a sheet is a permission prompt (denied, no card); an Install
# button in a normal window is the grant row that still asks.
ALLOW = {"ref": "e6", "label": "Install", "fingerprint": "fp_00000000000000e6"}


# E3: confirm classes still ask; no act without the Yes; on y exactly one press for that fingerprint
@pytest.mark.parametrize(("extra", "ref", "why"), [
    (DELETE, "e5", "always_confirm.delete"),
    (ALLOW, "e6", "always_confirm.grant"),
], ids=["delete", "grant"])  # fmt: skip
async def test_confirm_class_taps_need_a_yes(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                            extra: dict[str, Any], ref: str, why: str) -> None:  # fmt: skip
    no = await live(short_tmp, tmp_path, client_bin, typing(b"n\n"), script=[Text(f"tap {ref}\n")],
                    client=PressClient(extra=(extra,)))  # fmt: skip
    assert no.code == text.EXIT_TURN and no.acts() == []  # F067 security review: a No on delete/grant pauses
    assert "was not approved; paused" in no.err
    assert why in no.screen
    yes = await live(short_tmp, tmp_path, client_bin, typing(b"y\n"), script=[Text(f"tap {ref}\n")],
                     client=PressClient(extra=(extra,)))  # fmt: skip
    assert yes.code == text.EXIT_OK, yes.err
    [act] = yes.acts()
    assert act["body"]["args"] == {"op": "press"}
    assert act["body"]["target"]["fingerprint"] == extra["fingerprint"]


# E4: Rehearsal sends no act
async def test_rehearsal_tap_sends_no_act(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    run = await live(short_tmp, tmp_path, client_bin, None, script=TAP, client=PressClient(), live_flag=False)
    assert run.code == text.EXIT_OK, run.err
    assert run.acts() == [] and "act" not in run.client.types()
