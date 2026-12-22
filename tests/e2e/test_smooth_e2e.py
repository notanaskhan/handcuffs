"""F187 step 11 (ADR 0055): `hc run --live` over a fake client and a real pseudo-terminal.

A five-line task (put, tap Archive, put with a line break into a text area, tap an unlabelled control, tap
Delete) shows exactly one card, the Delete line's; the other four act with no prompt and no countdown. `n`
on the card: the delete is never sent. Labels are all on here, as F188 makes them by default.
"""

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from e2e.test_run_cli_live_confirm import Client, client_bin, live, typing  # noqa: F401  (fixture)
from hc.providers.fake import Text
from hc.session import session as session_module
from unit.safety.stage_support import lift_pre_undo_guard

# ADR 0067: the relaxed classes (delete, quit, high-risk apps) are the asking action here: [asks] on.
pytestmark = [pytest.mark.asyncio, pytest.mark.asks_on]
TEXTEDIT = "com.apple.TextEdit"
FIVE = [Text('put e7 "hello" at end\ntap e30\nput e31 "line one\\nline two" at end\ntap e32\ntap e33\n')]


def _rows(body: dict[str, Any]) -> None:
    base = body["elements"][0]

    def row(ref: str, role: str, label: str | None, fp: int) -> dict[str, Any]:
        return {**base, "ref": ref, "role": role, "label": label, "near": None, "value": None,
                "fingerprint": f"fp_{fp:016x}", "flags": ["enabled"]}  # fmt: skip

    body["elements"] += [row("e30", "AXButton", "Archive", 0x30),
                         {**row("e31", "AXTextArea", "Notes body", 0x31), "flags": ["enabled", "editable"]},
                         row("e32", "AXButton", None, 0x32),
                         row("e33", "AXButton", "Delete", 0x33)]  # fmt: skip


@pytest.fixture(autouse=True)
def _all_on(monkeypatch: pytest.MonkeyPatch) -> None:
    lift_pre_undo_guard(monkeypatch, TEXTEDIT)
    profile = dataclasses.replace(session_module.CLI_RUN_PROFILE, sends=True, spends=True)
    monkeypatch.setattr(session_module, "CLI_RUN_PROFILE", profile)


async def test_five_lines_one_card_and_no_means_no_delete(short_tmp: Path, tmp_path: Path,
                                                          client_bin: Path) -> None:  # noqa: F811  # fmt: skip
    fake = Client(app=TEXTEDIT, change=_rows, change_from=0)
    run = await live(short_tmp, tmp_path, client_bin, typing(b"n\n"), script=FIVE, client=fake)
    assert run.leaks == []
    assert run.screen.count("Delete") >= 1 and run.screen.count("deletes (always_confirm.delete)") == 1
    sent = [a["body"]["target"]["ref"] for a in run.acts() if a["body"].get("target")]
    assert sent == ["e7", "e30", "e31", "e32"], (sent, run.out, run.err)
    assert "e33" not in sent
    assert sum("declined: you said no" in x for x in run.out.splitlines() if not x.startswith("{")) == 1
    assert "heads-up" not in run.screen.casefold() and "countdown" not in run.screen.casefold()
