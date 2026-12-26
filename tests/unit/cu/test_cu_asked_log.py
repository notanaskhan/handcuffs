"""fix-actions (launch test 2026-12-26): every gate decision of a computer-use step reaches the steps log,
an asked one too, with how its card ended (`asked`: approved / declined / timeout / stopped / cancelled) and
the gate's closed reason ids. Before, a step whose card ended without a Yes left no `cu_step` line at all."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.core.refs import AppRef
from hc.session.confirm_types import CancelReason
from hc.session.live_confirm import Declined, Halted, asked_outcome
from hc.telemetry import steps_log
from hc.telemetry.steps_log import StepsLog
from unit.cu.cu_support import FakeCu, call, facts, play, rig
from unit.cu.test_cu_files import Card, files, item, outcome, stat

TRASH = files(action="trash", paths=["~/Downloads/a.dmg"])


def cu_steps(tmp_path: Path) -> list[dict[str, Any]]:
    lines = [json.loads(x) for f in tmp_path.rglob("*.jsonl") for x in f.read_text().splitlines()]
    return [r for r in lines if r["kind"] == "cu_step"]


@pytest.mark.parametrize(("answer", "asked", "status"), [(b"y\n", "approved", "done"),
                                                         (b"n\n", "declined", "declined")])  # fmt: skip
def test_an_asked_step_is_logged_with_its_card_ending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: bytes, asked: str, status: str
) -> None:
    log = StepsLog(tmp_path, FakeClock())
    monkeypatch.setattr(steps_log, "beside", lambda _timing: log)
    run = rig(FakeCu((TRASH,)), inputs=[stat(1, items=[item("a.dmg", "folder", 11)]),
                                        ("done", None, outcome(undo=None))])  # fmt: skip
    asyncio.run(play(run, "clear my downloads", confirm=Card(run.session, answer)))
    log.close()
    stat_line, trash_line = cu_steps(tmp_path)
    assert "asked" not in stat_line and stat_line["gate"] == "allow"
    assert trash_line["gate"] == "confirm_must" and trash_line["asked"] == asked
    assert trash_line["status"] == status and trash_line["rules"]
    assert "a.dmg" not in json.dumps(trash_line)


def test_card_endings_are_closed_values() -> None:
    assert asked_outcome(Halted()) == "stopped"
    assert asked_outcome(Declined(CancelReason.TIMEOUT)) == "timeout"
    assert asked_outcome(Declined(CancelReason.DECLINED)) == "declined"
    assert asked_outcome(Declined(CancelReason.OTHER)) == "cancelled"
    assert asked_outcome(object()) == "approved"
    assert {asked_outcome(Declined(r)) for r in CancelReason} <= steps_log.ASKED


def test_typing_a_draft_into_a_chat_field_named_by_a_format_string_just_runs() -> None:
    """The launch test's WhatsApp ask, at gate level: the compose field's name wraps the number in FSI ...
    PDI (a localized format string); the draft is typed with no card."""
    wa = "net.whatsapp.WhatsApp"
    box = facts("AXTextArea", "Message ⁨+91 72083 53261⁩", bundle=wa).model_copy(update={"in_web": False})
    run = rig(FakeCu((call("type", text="Housefly test 1"),), "ok"), hits=[box, box],
              target=AppRef(bundle_id=wa, pid=4242, name="WhatsApp"), never_ask=True)  # fmt: skip
    asyncio.run(play(run, "Send a WhatsApp message to +917208353261 saying Housefly test 1"))
    assert [m.body.member for m in run.link.of("input")] == ["type"]
    assert not [r for r in run.records() if r.get("event") == "held"]
