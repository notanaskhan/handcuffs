"""F063 (docs/sprints/F063.md § 1, T8): an undo's `expect` (the text the agent typed) is never printed by the
dispatcher: its human line and JSON record show only its length, whatever the outcome."""

import asyncio
import json

import pytest

from hc.act.dispatcher import Dispatcher
from hc.core.action import Action, Verb
from hc.core.ids import ActionId
from hc.safety.gate import Gate, Mode
from hc.safety.stages import default_stages
from unit.act.journal_support import CANARY, leaks
from unit.act.test_dispatcher import AGENT, NOTES, TURN, ctx


def undo_action() -> Action:
    units = len(CANARY.encode("utf-16-le", "surrogatepass")) // 2
    return Action(id=ActionId.new(), agent=AGENT, app=NOTES, verb=Verb.PUT, target="e3",
                  args={"text": "", "at": "range", "location": 4, "length": units, "expect": CANARY},
                  turn=TURN, line_no=1)  # fmt: skip


@pytest.mark.parametrize("mode", [Mode.REHEARSAL, Mode.LIVE])
@pytest.mark.parametrize("stopped", [False, True])
def test_expect_is_redacted_on_every_line(mode: Mode, stopped: bool) -> None:
    lines: list[str] = []
    d = Dispatcher(Gate(default_stages()), emit=lines.append, stopped=lambda: stopped)
    asyncio.run(d.dispatch(undo_action(), ctx(mode)))
    assert lines, "the dispatcher printed its event"
    for line in lines:
        assert leaks(line) == [], line
    human, record = lines[0], json.loads(lines[1])
    assert f"expect=<redacted {len(CANARY)} chars>" in human
    assert record["args"]["expect"] == f"<redacted {len(CANARY)} chars>"
