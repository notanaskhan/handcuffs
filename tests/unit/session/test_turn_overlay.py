"""F069 (contract § 3.2-3.4, Rev 2 R2.12-R2.14; evaluator FAIL items 1-2, mutants M10a, M20, M20b): the cursor
over a whole turn, through the real `run_turn` and `Session._deliver`.

- The turn-start hide goes out exactly once, before the turn's first observe (the agent's panel is created
  hidden), and a hide is the last overlay on every turn end: done, error, stop and cancel.
- Rehearsal sends no cursor move (no act is written); the two hides still go out when the client announced
  `overlay` (ADR 0049: harmless, the panel stays hidden).
- A `keys` act at focus gets the focused row's centre through `Session._deliver`.
FakeLink, FakeProvider, FakeClock; no socket, no client.
"""

import asyncio
from typing import Any

import pytest

from hc.act.dispatcher import Dispatcher
from hc.act.journal import UndoJournal
from hc.core.action import Verb
from hc.core.clock import FakeClock
from hc.observe.table import ElementTable, Row
from hc.providers.fake import FakeProvider, Stall
from hc.safety.gate import Gate, Outcome
from hc.safety.tickets import TicketKeys
from hc.session import run_loop
from hc.session.act_send import ActSender
from hc.session.run_once import RunSettings, TurnIO, run_turn
from hc.session.session import Session
from hc.session.stop import StopSwitch, run_tracked
from hc.wire.common import Point
from hc.wire.outbox import ActOutbox
from unit.safety.binding import ARM_ID
from unit.safety.ticket_support import Fixed, act, live_ctx
from unit.session.run_support import NOTES, FakeLink, lines, observation

pytestmark = pytest.mark.asyncio
LIMIT_S = 5.0  # a hard bound: a regression fails here instead of hanging the run


class Rig:
    def __init__(self, script: Any, *, overlay: bool = True) -> None:
        self.switch = StopSwitch()
        self.printed: list[str] = []
        self.link = FakeLink(observation())
        self.acts = ActSender(send=self.link.send, stopped=self.switch.is_stopped, clock=FakeClock(),
                              outbox=ActOutbox(), arm_id=lambda: None, emit=self.printed.append,
                              overlay=overlay, journal=UndoJournal())  # fmt: skip
        self.session = Session(target=NOTES, self_bundle_ids=frozenset(), emit=self.printed.append,
                               clock=FakeClock(), ui_language="en", stop=self.switch,
                               acts=self.acts)  # fmt: skip
        provider = script if hasattr(script, "stream") else FakeProvider(list(script))
        self.settings = RunSettings(loop=False, provider=provider, model="fake-model", reply_grace_s=0.2)
        self.io = TurnIO(send=self.link.send, inbox=self.link.inbox, lost=self.link.lost, clock=FakeClock(),
                         timing=None, out=self.printed.append, err=self.printed.append)  # fmt: skip

    async def run(self) -> Any:
        work = run_turn(self.session, "Add bread", self.io, self.settings)
        return await asyncio.wait_for(run_tracked(self.switch, self.session.agent.id, work), LIMIT_S)

    def kinds(self) -> list[str]:
        return [getattr(m, "type", "?") for m in self.link.sent]

    def overlays(self) -> list[Any]:
        return [m for m in self.link.sent if getattr(m, "type", None) == "overlay"]


def assert_hidden_at_both_ends(r: Rig) -> None:
    kinds = r.kinds()
    overlays = r.overlays()
    assert kinds[0] == "overlay" and overlays[0].body.cursor is None  # the turn-start hide, first of all
    assert kinds.count("observe") == 0 or kinds.index("overlay") < kinds.index("observe")
    assert overlays[-1].body.cursor is None and kinds[-1] == "overlay"  # the turn-end hide, last of all
    assert all(o.agent == overlays[0].agent for o in overlays)


async def test_done_hides_at_start_once_and_at_the_end() -> None:
    r = Rig(lines("say done"))
    await r.run()
    assert_hidden_at_both_ends(r)
    first_observe = r.kinds().index("observe")
    assert r.kinds()[:first_observe].count("overlay") == 1  # exactly one turn-start hide (M20b)


async def test_rehearsal_moves_no_cursor_and_only_hides() -> None:
    r = Rig(lines("tap e1", "say done"))
    await r.run()
    assert "act" not in r.kinds()
    assert [o.body.cursor for o in r.overlays()] == [None, None]  # ADR 0049: hides only, in Rehearsal


async def test_not_announced_sends_no_overlay_at_all() -> None:
    r = Rig(lines("say done"), overlay=False)
    await r.run()
    assert "overlay" not in r.kinds()


async def test_an_error_still_hides_last(monkeypatch: pytest.MonkeyPatch) -> None:
    async def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(run_loop, "turns", broken)
    r = Rig(lines("say done"))
    await r.run()
    assert r.overlays()[-1].body.cursor is None and r.kinds()[-1] == "overlay"
    assert [o.body.cursor for o in r.overlays()] == [None, None]


async def test_a_stop_still_hides_last() -> None:
    r = Rig([Stall()])
    task = asyncio.create_task(r.run())
    for _ in range(200):
        if "observe" in r.kinds():
            break
        await asyncio.sleep(0.005)
    r.switch.stop("button")
    await asyncio.wait_for(task, LIMIT_S)
    assert_hidden_at_both_ends(r)


async def test_a_cancel_still_hides_last_then_cancels() -> None:
    r = Rig([Stall()])
    task = asyncio.create_task(r.run())
    for _ in range(200):
        if "observe" in r.kinds():
            break
        await asyncio.sleep(0.005)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, LIMIT_S)
    assert_hidden_at_both_ends(r)


# --- M10a: an act at focus points at the focused row, through Session._deliver -----------------------------


def _row(ref: str, frame: tuple[int, int, int, int], focused: bool = False) -> Row:
    flags = frozenset({"enabled", "focused"} if focused else {"enabled"})
    return Row(ref=ref, role="AXTextField", label="Body", frame=frame, flags=flags, fingerprint=f"fp_{ref}")


async def test_a_keys_act_at_focus_points_at_the_focused_row() -> None:
    keys = TicketKeys()
    keys.new_session()
    clock = FakeClock()
    dispatcher = Dispatcher(Gate([Fixed(Outcome.ALLOW)]), emit=lambda _: None, tickets=keys.issuer(),
                            armed=lambda: True, clock=clock, stopped=lambda: False, outbox=ActOutbox(),
                            arm_id=lambda: ARM_ID)  # fmt: skip
    done = await dispatcher.dispatch(act(Verb.KEYS, None, combo="cmd+b"), live_ctx())
    assert done.event == "ready" and done.act is not None and done.act.body.target is None
    session = Session(target=NOTES, self_bundle_ids=frozenset(), emit=lambda _: None, clock=clock,
                      ui_language="en", stop=StopSwitch())  # fmt: skip
    rows = (_row("e1", (0, 0, 10, 10)), _row("e2", (100, 200, 40, 20), focused=True))
    table = ElementTable(gen=7, app_name="Notes", window_title=None, has_window=True, reach="ok",
                         capability="ax_full", rows=rows)  # fmt: skip
    session.resolver.load(table, frozenset({"e1", "e2"}))
    out = await session._deliver(done, act(Verb.KEYS, None, combo="cmd+b"))
    assert out.cursor == Point(x=120, y=210)
