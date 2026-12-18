"""F069 test step 2 (§ 3.3-3.4, Rev 2 R2.12-R2.14; mutants M9, M10, M15, M16, M20, M30): the cursor's overlay
goes out right before each act's write, and never changes the act.

The real Dispatcher and issuer make the ticketed acts; the cursor point is attached as Session._deliver does
(`replace(done, cursor=...)`). A fake `send` records the wire order. FakeClock only; no socket, no client.
"""

import asyncio
import json
from dataclasses import replace
from typing import Any

import pytest

from hc.act.dispatcher import Dispatched, Dispatcher
from hc.act.journal import UndoJournal
from hc.core.action import Verb
from hc.core.clock import FakeClock
from hc.safety.gate import Gate, Outcome
from hc.safety.tickets import TicketKeys
from hc.session import overlay_send
from hc.session.act_send import RESULT_TIMEOUT_S, ActSender
from hc.session.overlay_send import HIDE_LIMIT_S, OverlaySender, hide_cursor
from hc.wire.codec import Act, Message
from hc.wire.common import Point
from hc.wire.outbox import ActOutbox
from unit.safety.binding import ARM_ID
from unit.safety.ticket_support import Fixed, act, live_ctx
from unit.session.test_act_send import result_message

pytestmark = pytest.mark.asyncio
CANARY_X, CANARY_Y = 424242, 737373
HARD_S = 2.0  # evaluator L-b: a regression (an unbounded wait) fails here instead of hanging the run


class Rig:
    def __init__(self, *, overlay: bool = True, overlay_raises: bool = False) -> None:
        self.clock = FakeClock()
        self.outbox = ActOutbox()
        self.out: list[str] = []
        self.written: list[Message] = []
        self.stopped = False
        self.overlay_raises = overlay_raises
        keys = TicketKeys()
        keys.new_session()
        self.dispatcher = Dispatcher(Gate([Fixed(Outcome.ALLOW)]), emit=self.out.append,
                                     tickets=keys.issuer(), armed=lambda: True, clock=self.clock,
                                     stopped=lambda: self.stopped, outbox=self.outbox,
                                     arm_id=lambda: ARM_ID)  # fmt: skip
        self.sender = ActSender(send=self.send, stopped=lambda: self.stopped, clock=self.clock,
                                outbox=self.outbox, arm_id=lambda: ARM_ID, emit=self.out.append,
                                timeout_s=RESULT_TIMEOUT_S, overlay=overlay,
                                journal=UndoJournal())  # fmt: skip

    async def send(self, message: Message) -> None:
        if message.type == "overlay":
            if self.overlay_raises:
                raise ConnectionError("gone")
            self.written.append(message)
            return
        assert self.outbox.take(message), "only an outbox act, once"
        self.written.append(message)
        if isinstance(message, Act):
            self.sender.results.deliver(result_message(message))

    async def ready(self, verb: Verb = Verb.TAP, target: str | None = "e1",
                    cursor: Point | None = None, **args: Any) -> Dispatched:  # fmt: skip
        done = await self.dispatcher.dispatch(act(verb, target, **args), live_ctx())
        assert done.event == "ready" and done.act is not None
        return replace(done, cursor=cursor)

    def kinds(self) -> list[str]:
        return [m.type for m in self.written]

    def cursors(self) -> list[Point | None]:
        return [m.body.cursor for m in self.written if m.type == "overlay"]  # type: ignore[union-attr]


async def test_each_act_is_preceded_by_its_overlay() -> None:
    r = Rig()
    steps = [
        await r.ready(Verb.TAP, "e1", Point(x=6, y=6)),
        await r.ready(Verb.TAP, "e1", Point(x=50, y=60)),
        await r.ready(Verb.KEYS, None, None, combo="cmd+b"),  # at focus, no frame: the last point (c)
        await r.ready(Verb.TAP, "e1", Point(x=7, y=8)),
    ]
    for done in steps:
        await r.sender.deliver(done)
    assert r.kinds() == ["overlay", "act"] * 4
    assert r.cursors() == [Point(x=6, y=6), Point(x=50, y=60), Point(x=50, y=60), Point(x=7, y=8)]
    for overlay, sent in zip(r.written[::2], r.written[1::2], strict=True):
        assert overlay.agent == sent.agent  # agent ids flow (I-7)


async def test_nothing_to_point_at_sends_no_overlay_and_the_act_goes() -> None:
    r = Rig()
    await r.sender.deliver(
        await r.ready(Verb.KEYS, None, None, combo="cmd+b")
    )  # (d): no frame, no last point
    assert r.kinds() == ["act"]


async def test_not_announced_sends_no_overlay_and_the_same_act() -> None:
    on, off = Rig(), Rig(overlay=False)
    for r in (on, off):
        await r.sender.deliver(await r.ready(cursor=Point(x=1, y=2)))
    assert off.kinds() == ["act"]
    assert [m.type for m in on.written if m.type != "overlay"] == off.kinds()
    assert _strip(on.out) == _strip(off.out)  # I-5: the same lines and records


async def test_a_failing_overlay_never_changes_the_act() -> None:
    bad, good = Rig(overlay_raises=True), Rig(overlay=False)
    a = await bad.sender.deliver(await bad.ready(cursor=Point(x=1, y=2)))
    b = await good.sender.deliver(await good.ready(cursor=Point(x=1, y=2)))
    assert bad.kinds() == ["act"] and (a.sent, a.status) == (b.sent, b.status) == (True, "verified")
    assert _strip(bad.out) == _strip(good.out)


async def test_a_stopped_run_sends_no_overlay_and_no_act() -> None:
    r = Rig()
    done = await r.ready(cursor=Point(x=1, y=2))
    r.stopped = True
    out = await r.sender.deliver(done)
    assert r.written == [] and out.event == "denied"


async def test_expiry_is_still_checked_after_the_overlay() -> None:
    from hc.safety.tickets import TICKET_TTL_NS

    r = Rig()
    done = await r.ready(cursor=Point(x=1, y=2))
    r.clock.advance(TICKET_TTL_NS + 1)
    out = await r.sender.deliver(done)
    assert r.kinds() == ["overlay"] and out.event == "denied"


async def test_the_point_never_reaches_a_line_or_record() -> None:
    r = Rig()
    await r.sender.deliver(await r.ready(cursor=Point(x=CANARY_X, y=CANARY_Y)))
    assert r.cursors() == [Point(x=CANARY_X, y=CANARY_Y)]
    printed = "\n".join(r.out)
    assert str(CANARY_X) not in printed and str(CANARY_Y) not in printed


async def test_a_bring_forward_notice_keeps_the_cursor() -> None:
    r = Rig()
    await r.sender.deliver(await r.ready(cursor=Point(x=3, y=4)))
    shown = await r.sender._notice("agt_1", "Bringing Notes forward until this task is done")
    assert shown
    last = r.written[-1]
    assert last.type == "overlay" and last.body.cursor == Point(x=3, y=4)  # type: ignore[union-attr]


# --- the turn's start and end (R2.12, R2.14) ---------------------------------------------------------------


class Hanging:
    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, message: Any) -> None:
        self.calls += 1
        await asyncio.Event().wait()


async def test_hide_cursor_sends_one_hide() -> None:
    r = Rig()
    await r.sender.deliver(await r.ready(cursor=Point(x=1, y=2)))
    await hide_cursor(r.sender, "agt_1")
    assert r.written[-1].type == "overlay" and r.written[-1].body.cursor is None  # type: ignore[union-attr]


async def test_hide_cursor_without_a_sender_does_nothing() -> None:
    await hide_cursor(None, "agt_1")


@pytest.mark.timing
async def test_a_hanging_hide_is_bounded() -> None:
    sender = OverlaySender(clock=FakeClock(), stopped=lambda: False, announced=True)
    hang = Hanging()
    sender.bind(hang)
    loop = asyncio.get_running_loop()
    start = loop.time()
    await asyncio.wait_for(sender.hide_bounded("agt_1"), HARD_S)
    assert hang.calls == 1 and loop.time() - start < HIDE_LIMIT_S + 0.2


async def test_a_raising_hide_never_raises() -> None:
    sender = OverlaySender(clock=FakeClock(), stopped=lambda: False, announced=True)

    async def broken(message: Any) -> None:
        raise ConnectionError("gone")

    sender.bind(broken)
    await sender.hide_bounded("agt_1")


async def test_a_cancel_during_the_hide_still_hides_then_reraises() -> None:
    sender = OverlaySender(clock=FakeClock(), stopped=lambda: False, announced=True)
    hang = Hanging()
    sender.bind(hang)
    task = asyncio.create_task(sender.hide_bounded("agt_1"))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, HARD_S)
    assert hang.calls == 1


async def test_hides_even_when_stopped() -> None:
    written: list[Any] = []

    async def send(message: Any) -> None:
        written.append(message)

    sender = OverlaySender(clock=FakeClock(), stopped=lambda: True, announced=True)
    sender.bind(send)
    assert not await sender.move("agt_1", Point(x=1, y=1))  # never a move once stopped
    await sender.hide_bounded("agt_1")
    assert [m.body.cursor for m in written] == [None]


async def test_the_limit() -> None:
    assert overlay_send.HIDE_LIMIT_S <= 0.1


def _strip(lines: list[str]) -> list[str]:
    """Lines with the per-act ids removed (two rigs mint different ids)."""
    out = []
    for line in lines:
        if line.startswith("{"):
            record = json.loads(line)
            record.pop("action_id", None)
            record.pop("decision_id", None)
            out.append(json.dumps(record, sort_keys=True))
        else:
            out.append(" ".join(w for w in line.split() if not w.startswith(("act_", "dec_"))))
    return out


# --- security review L4: a slow overlay write never holds the act ------------------------------------------


@pytest.mark.timing
async def test_a_hanging_overlay_never_holds_the_act() -> None:
    r = Rig()
    hang = Hanging()
    real = r.send

    async def send(message: Message) -> None:
        if message.type == "overlay":
            await hang(message)
        await real(message)

    r.sender.bind(send)
    loop = asyncio.get_running_loop()
    start = loop.time()
    out = await asyncio.wait_for(r.sender.deliver(await r.ready(cursor=Point(x=1, y=2))), HARD_S)
    assert hang.calls == 1 and out.sent is True and out.status == "verified"
    assert loop.time() - start < overlay_send.MOVE_LIMIT_S + 0.2


async def test_the_move_limit_is_short() -> None:
    assert overlay_send.MOVE_LIMIT_S <= 0.05


# --- contract § 8a: the brain's cost of the cursor per act -----------------------------------------------


@pytest.mark.timing
async def test_the_cursor_adds_well_under_half_a_millisecond_per_act() -> None:
    import statistics
    import time

    """Load-robust (evaluator): on and off batches are interleaved, so both see the same load, and each side
    is the lower quartile of its per-act times (preempted acts only ever add time). The real cost is one
    overlay message built and written; ADR 0049 records the measured figure."""
    rigs = {False: Rig(overlay=False), True: Rig(overlay=True)}
    times: dict[bool, list[float]] = {False: [], True: []}
    for _ in range(20):
        for overlay in (False, True):
            r = rigs[overlay]
            for _ in range(20):
                done = await r.ready(cursor=Point(x=1, y=2))
                start = time.perf_counter()
                await r.sender.deliver(done)
                times[overlay].append(time.perf_counter() - start)

    def low(values: list[float]) -> float:
        return statistics.quantiles(values, n=4)[0]

    off, on = low(times[False]), low(times[True])
    assert (on - off) * 1000 < 0.5, f"lower quartile on {on * 1000:.3f} ms vs off {off * 1000:.3f} ms"
