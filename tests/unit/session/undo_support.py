"""F063 test support: an armed Live `hc run` rig (step_support.live_rig: real Gate, Dispatcher, tickets and
ActSender; StepLink as the client) whose journal already holds the agent's typed inserts, and one call of
`undo_last` on it."""

from collections.abc import Sequence
from typing import Any

from hc.act.journal import APPLIED, UndoJournal
from hc.core.clock import FakeClock
from hc.session import undo_step
from hc.session.run_once import TurnIO
from unit.act.journal_support import FP, make_act
from unit.session.run_support import element
from unit.session.step_support import ROWS, Change, LiveRun, live_rig

PID = 4242  # protocol/fixtures/valid/observation.json
BEFORE = "milk"
AGENT = "agt_cli"


def field(value: str | None, *, fp: str = FP, ref: str = "e7", role: str = "AXTextArea") -> dict[str, Any]:
    return element(
        ref, role, None, flags=("enabled", "editable", "focused"), value=value, fp=fp, near="Notes body"
    )


def journal(run: LiveRun) -> UndoJournal:
    assert run.session.acts is not None
    return run.session.acts.journal


def typed(run: LiveRun, text: str, location: int, action_id: str = "act_typed1", *, pid: int = PID) -> None:
    """One insert the agent typed earlier in this session, settled applied with its proven range."""
    j = journal(run)
    j.record(make_act(text=text, action_id=action_id, agent=AGENT, pid=pid), 1)
    units = len(text.encode("utf-16-le", "surrogatepass")) // 2
    assert j.settle(AGENT, action_id, APPLIED, (location, units)) is not None


def status(run: LiveRun, action_id: str = "act_typed1") -> str:
    found = journal(run).find(AGENT, action_id)
    assert found is not None
    return found.status


def undo_rig(value: str | None = BEFORE + "more", *, rows: list[dict[str, Any]] | None = None,
             results: Sequence[tuple[str, str | None]] = (), change: Change | None = None,
             live: bool = True, private: bool = False) -> LiveRun:  # fmt: skip
    run = live_rig(rows=rows if rows is not None else [*ROWS, field(value)], results=results, change=change,
                   live=live, private=private)  # fmt: skip
    return run


def io_for(run: LiveRun, err: list[str] | None = None) -> TurnIO:
    sink = err if err is not None else []
    return TurnIO(send=run.link.send, inbox=run.link.inbox, lost=run.link.lost, clock=FakeClock(),
                  timing=run.spans, out=run.printed.append, err=sink.append)  # fmt: skip


async def undo(run: LiveRun) -> undo_step.UndoResult:
    return await undo_step.undo_last(run.session, io_for(run), grace_s=0.2)


def lines(run: LiveRun) -> list[str]:
    return [line for line in run.printed if not line.startswith("{")]
