"""Batch B sitting 3: the second of two puts in one turn was always `refused (focus_changed)`.

The first put marks the turn's focus stale (resolver.after), so the second put's ticket carried
`focus_fp: null`, and the client refuses every insert without a judged focus. The fix (ADR 0056): a put's
focus is re-bound from the step check's fresh observation, only when exactly one element is focused there and
it is the put's own judged target. These tests drive `hc run --live` with a fake client that answers every
act verified.
"""

import copy
from pathlib import Path
from typing import Any

import pytest

from e2e.support import FakeChild, forever, observation_for
from e2e.test_run_cli_live import ARM_TYPES
from e2e.test_run_cli_live_act import FOCUSED_E7, acts, run_lines
from hc.providers.fake import Text
from unit.safety.stage_support import lift_pre_undo_guard


@pytest.fixture(autouse=True)
def _undo_guard_lifted(monkeypatch: pytest.MonkeyPatch) -> None:
    lift_pre_undo_guard(monkeypatch, "com.apple.Notes")


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


TWO_PUTS = [Text('put e7 "bread" at end\nput e7 " milk" at end\n')]
BUTTON_E1 = "fp_00000000000000a1"


def _focus(message: dict[str, Any], fingerprint: str | None) -> dict[str, Any]:
    """The observation with only `fingerprint` focused (None: nothing focused)."""
    message = copy.deepcopy(message)
    for element in message["body"]["elements"]:
        flags = [f for f in element["flags"] if f != "focused"]
        if element["fingerprint"] == fingerprint:
            flags.append("focused")
        element["flags"] = flags
    return message


def two_put_client(after_first_act: str | None = FOCUSED_E7) -> Any:
    """Answers arm and every act; observations focus e7 until the first act, then `after_first_act`."""

    async def run(child: FakeChild) -> int | None:
        child.capabilities, child.tap, child.types = ("stop_tap",), "ok", ARM_TYPES
        conn = await child.connect()
        observes, acted = 0, False
        while True:
            try:
                message = await conn.recv(timeout=60)
            except Exception:
                break
            child.requests.append(message)
            if message["type"] == "arm":
                await conn.send({"agent": "agt_session", "id": "msg_armresult0001", "ts_ns": 1, "v": 1,
                                 "type": "arm_result", "body": {"reply_to": message["id"], "status": "armed",
                                                                "reason": None}})  # fmt: skip
            elif message["type"] == "act":
                acted = True
                await conn.send({"agent": message["agent"], "id": f"msg_actresult{len(child.requests):04d}",
                                 "ts_ns": 1, "v": 1, "type": "act_result",
                                 "body": {"action_id": message["body"]["action_id"], "status": "verified",
                                          "reason": None, "ax_error": None, "readback": None, "act_us": 1200,
                                          "verify_us": 300, "range": None, "via": None}})  # fmt: skip
            elif message["type"] == "observe":
                seen = observation_for(message, "observation", gen=41 + observes)
                observes += 1
                await conn.send(_focus(seen, after_first_act) if acted else seen)
        await forever()
        return None

    return run


@pytest.mark.asyncio
async def test_the_second_put_of_a_turn_carries_its_target_as_the_focus(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    result = await run_lines(short_tmp, tmp_path, client_bin, two_put_client(), TWO_PUTS)
    first, second = acts(result)
    assert first["body"]["focus_fp"] == FOCUSED_E7
    assert second["body"]["focus_fp"] == FOCUSED_E7, "re-bound from the step check's fresh observation"
    assert second["body"]["target"] == {"ref": "e7", "fingerprint": FOCUSED_E7}
    assert second["body"]["gen"] == first["body"]["gen"]  # the turn's judged gen: nothing else is adopted
    assert result.code == 0, result.err


@pytest.mark.parametrize("moved_to", [BUTTON_E1, None])
@pytest.mark.asyncio
async def test_a_focus_that_left_the_target_is_never_re_bound(
    short_tmp: Path, tmp_path: Path, client_bin: Path, moved_to: str | None
) -> None:
    """The fresh observation shows focus elsewhere (or nowhere): the second put keeps no judged focus, so the
    client refuses it (`focus_changed`), as before."""
    result = await run_lines(short_tmp, tmp_path, client_bin, two_put_client(moved_to), TWO_PUTS)
    sent = acts(result)
    assert sent[0]["body"]["focus_fp"] == FOCUSED_E7
    assert all(act["body"]["focus_fp"] is None for act in sent[1:])
