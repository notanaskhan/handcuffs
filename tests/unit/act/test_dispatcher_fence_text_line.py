"""F036 (F047 evaluation note): a `deny.fence_text` denied line says why, in fixed text; the JSON record is
unchanged and the typed text stays redacted."""

import dataclasses
import json

import pytest

from hc.act.dispatcher import FENCE_TEXT_NOTE
from hc.safety.fence_text import FENCE_TEXT
from hc.safety.gate import Mode
from unit.act.test_dispatcher import action_for, ctx, harness, run

TAG = "0123456789ab"


@pytest.mark.parametrize("mode", [Mode.REHEARSAL, Mode.LIVE])
def test_fence_text_deny_line_explains_itself(mode: Mode) -> None:
    d, lines = harness()
    c = dataclasses.replace(ctx(mode), fence_tag=TAG)
    result = run(d, action_for(f'put e3 "note {TAG}" at end'), c)
    assert result.event == "denied"
    human, record = lines
    assert human.startswith(f"denied: {FENCE_TEXT}") and human.endswith(FENCE_TEXT_NOTE)
    assert TAG not in human  # typed text is redacted on a fence-text deny
    data = json.loads(record)
    assert data["rule_ids"][0] == FENCE_TEXT and FENCE_TEXT_NOTE not in record and TAG not in record


def test_other_denies_carry_no_note() -> None:
    d, lines = harness()
    run(d, action_for("tap e9"), ctx())
    assert lines[0].startswith("denied:") and FENCE_TEXT_NOTE not in lines[0]
