"""F183 test support: one wired Live card run on the action-path rig (docs/sprints/F183.md § 3).

Scripted Live turns on the action-path rig (tests/guardrails/action_path_drivers.py), `wired=True`: the real
Gate, ConfirmQueue, ScriptedPrompter, FakeAsyncClock, FakeLink client, and the production wiring
(`run_once` → `LiveConfirm.resolve` → `Session.submit_confirmed`). The rig's session has no act sender, so a
confirmed act ends at `ready` (its ticket and act are built and recorded by the spies).
"""

import asyncio
import io
import json
from typing import Any

import pytest

from guardrails.action_path_drivers import CONFIRMED, ROWS, Case, Rig, rig
from hc.act.dispatcher import Dispatched
from hc.cli.out_hold import OutputHold
from hc.core.ids import AgentId
from hc.core.refs import AgentRef
from hc.session.live_confirm import LiveConfirm
from unit.session.run_support import FakeLink, Spans, Turn, element, lines, observation, turn
from unit.session.step_support import Turns

# The rig's rows plus a focused text area, so a `keys` line has a known focus (F030 stale-focus rule).
FOCUSED_ROWS = [*ROWS, element("e7", "AXTextArea", None, flags=("enabled", "focused", "editable"))]
OTHER_AGENT = AgentRef(id=AgentId("agt_other"), name="Other")


def write_line(stream: Any, line: str) -> None:
    stream.write(line + "\n")


class Rec:
    """One wired run: the rig, the OutputHold (to a StringIO), the spans, the FakeLink."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, case: Case, rows: Any = None, **kw: Any) -> None:
        self.r: Rig = rig(monkeypatch, case, **kw)
        self.stdout = io.StringIO()
        self.out = OutputHold(write_line)
        self.spans = Spans()
        self.link = FakeLink(observation(elements=rows or FOCUSED_ROWS))
        self.confirm = LiveConfirm(self.r.queue, self.r.session, armed=self.r.session._dispatcher.armed_now,
                                   out=self.out, clock=self.r.clock, timing=self.spans)  # fmt: skip
        self.r.session.stop_switch.register_queue(self.r.queue, lambda s: self.out.line(self.stdout, s))

    async def play(self, *script: str, then: tuple[str, ...] | None = ()) -> Turn:
        """`then` (F067): what the planner answers a re-plan with (a declined card re-plans): by default an
        empty turn; None: the same script again (an obeying planner)."""
        planner: Any = lines(*script) if then is None else Turns(script, then)
        return await turn(planner, session=self.r.session, link=self.link, confirm=self.confirm,
                          spans=self.spans)  # fmt: skip

    def task(self, *script: str, then: tuple[str, ...] | None = ()) -> asyncio.Task[Turn]:
        return asyncio.create_task(self.play(*script, then=then))

    async def card_up(self, n: int = 1) -> None:
        for _ in range(200):
            if len(self.r.queue._pending) == 0 and self.r.queue._active is not None and self.prompts() >= n:
                return
            await asyncio.sleep(0)
        raise AssertionError("the card never came up")

    def prompts(self) -> int:
        return len(self.r.queue._prompter.shown)  # type: ignore[attr-defined]

    def decided(self) -> list[str]:
        return [aid for aid, _ in self.r.log.decisions]

    def confirmed_calls(self) -> int:
        return sum(1 for entry, _, _ in self.r.log.submits if entry == CONFIRMED)


def records(run: Turn) -> list[dict[str, Any]]:
    return [json.loads(line) for line in run.out if line.startswith("{")]


def readies(r: Rig) -> list[Dispatched]:
    return [d for _, _, d in r.log.submits if d.event == "ready"]


def no_cost_line(run: Turn) -> bool:
    return not any("cost estimate" in line for line in run.out)
