"""F049 (contract § 1.2-1.3, Rev 2 V3/V11): sending a `ready` act and waiting for its `act_result`.

The real Dispatcher and ticket issuer make a ticketed act; a fake `send` stands for BrainServer.send.
FakeClock only; no socket, no client, no real input.
"""

import asyncio
import json
from collections.abc import Callable
from typing import Any

import pytest

from hc.act.dispatcher import Dispatched, Dispatcher
from hc.act.journal import UndoJournal
from hc.core.clock import FakeClock
from hc.safety.gate import Gate, Outcome
from hc.safety.tickets import TICKET_TTL_NS, TicketKeys
from hc.session import act_send
from hc.session.act_send import RESULT_TIMEOUT_S, ActResults, ActSender
from hc.wire.act import ActResultBody
from hc.wire.codec import Act, ActResult, Message
from hc.wire.outbox import ActOutbox
from unit.safety.binding import ARM_ID
from unit.safety.ticket_support import Fixed, act, live_ctx

pytestmark = pytest.mark.asyncio
CANARY = "CANARY-screen-text-7f3a"


def result_message(a: Act, status: str = "verified", reason: str | None = None, *, agent: str | None = None,
                   readback: str | None = None) -> ActResult:  # fmt: skip
    timed = status != "refused"
    body = ActResultBody(action_id=a.body.action_id, status=status, reason=reason, ax_error=None,  # type: ignore[arg-type]
                         readback=readback, act_us=1200 if timed else None, verify_us=None,
                         range=None, via=None)  # fmt: skip
    return ActResult(v=1, id="msg_resultaaaa1", agent=agent or a.agent, ts_ns=1, type="act_result", body=body)


class Rig:
    def __init__(self, answer: Callable[[Rig, Act], None] | None = None, *, raises: bool = False) -> None:
        self.clock = FakeClock()
        self.outbox = ActOutbox()
        self.out: list[str] = []
        self.written: list[Message] = []
        self.stopped = False
        self.order: list[str] = []
        self.answer, self.raises = answer, raises
        keys = TicketKeys()
        keys.new_session()
        self.dispatcher = Dispatcher(Gate([Fixed(Outcome.ALLOW)]), emit=self.out.append,
                                     tickets=keys.issuer(), armed=lambda: True, clock=self.clock,
                                     stopped=lambda: self.stopped, outbox=self.outbox,
                                     arm_id=lambda: ARM_ID)  # fmt: skip
        self.sender = ActSender(send=self.send, stopped=lambda: self.stopped, clock=self.clock,
                                outbox=self.outbox, arm_id=lambda: ARM_ID, emit=self.out.append,
                                timeout_s=RESULT_TIMEOUT_S, journal=UndoJournal())  # fmt: skip

    async def send(self, message: Message) -> None:
        self.order.append("send")
        assert not self.stopped, "a stop was observed and the act was still written"
        if self.raises:
            raise ConnectionError("gone")
        assert self.outbox.take(message), "only an outbox act, once (BrainServer.send's rule)"
        self.written.append(message)
        if self.answer is not None and isinstance(message, Act):
            self.answer(self, message)

    async def ready(self) -> Dispatched:
        done = await self.dispatcher.dispatch(act(), live_ctx())
        assert done.event == "ready" and done.act is not None and self.out == []
        return done

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.out if line.startswith("{")]


def verified(r: Rig, a: Act) -> None:
    r.sender.results.deliver(result_message(a))  # delivered inside `send`: the future already exists


async def test_a_ready_act_is_written_once_then_acting_then_the_result_line() -> None:
    r = Rig(verified)
    done = await r.sender.deliver(await r.ready())
    assert len(r.written) == 1 and done.sent is True and done.status == "verified"
    assert r.out[0].startswith("acting: [Ada · Notes] tap e1") and json.loads(r.out[1])["event"] == "acting"
    assert r.out[2] == "result: done (checked)"
    assert r.records()[-1] == {"event": "result", "action_id": done.act.body.action_id, "agent": "agt_1",  # type: ignore[union-attr]
                               "status": "verified", "reason": None, "act_us": 1200}  # fmt: skip
    assert len(r.outbox) == 0 and not any("ready:" in line for line in r.out)


async def test_the_written_act_carries_the_binding() -> None:
    r = Rig(verified)
    await r.sender.deliver(await r.ready())
    body = r.written[0].body
    assert body.arm_id == ARM_ID and body.expires_ns == 1_000_000_000 + TICKET_TTL_NS  # type: ignore[union-attr]  # FakeClock start


async def test_a_stop_before_the_write_sends_nothing_and_drops_the_act() -> None:
    r = Rig(verified)
    done = await r.ready()
    r.stopped = True
    out = await r.sender.deliver(done)
    assert r.written == [] and r.order == [] and len(r.outbox) == 0
    assert (
        out.event == "denied" and out.act is None and r.out == ["denied: deny.stopped  (not sent)", r.out[1]]
    )
    assert r.records()[-1]["rule_ids"] == ["deny.stopped"]


async def test_an_expired_ticket_is_never_written() -> None:
    r = Rig(verified)
    done = await r.ready()
    r.clock.advance(TICKET_TTL_NS + 1)
    out = await r.sender.deliver(done)
    assert (
        r.written == [] and out.event == "denied" and r.records()[-1]["rule_ids"] == ["gate.ticket_refused"]
    )


async def test_the_expiry_boundary_still_sends() -> None:
    r = Rig(verified)
    done = await r.ready()
    r.clock.advance(TICKET_TTL_NS)
    assert (await r.sender.deliver(done)).sent is True


async def test_a_raising_send_is_denied_and_never_prints_acting() -> None:
    r = Rig(raises=True)
    out = await r.sender.deliver(await r.ready())
    assert out.event == "denied" and not any(line.startswith("acting:") for line in r.out)
    assert len(r.outbox) == 0


@pytest.mark.parametrize(
    ("status", "reason", "line"),
    [
        ("refused", "replayed", "result: refused (replayed)"),
        ("refused", "focus_changed", "result: refused (focus_changed)"),
        ("failed", "no_effect", "result: not done (no_effect)"),
        ("failed", "mismatch", "result: not done (mismatch)"),  # F058 v1.6
        ("failed", "stale", "result: not done (stale)"),  # F058 v1.6: the field changed before the write
        ("unverifiable", None, "result: may have happened (couldn't check)"),
    ],
)
async def test_each_client_answer_is_a_fixed_line_and_never_echoes_readback(
    status: str, reason: str | None, line: str
) -> None:
    def answer(r: Rig, a: Act) -> None:
        readback = CANARY if status in ("failed", "unverifiable") else None
        r.sender.results.deliver(result_message(a, status, reason, readback=readback))

    r = Rig(answer)
    done = await r.sender.deliver(await r.ready())
    assert done.status == status and line in r.out and CANARY not in "\n".join(r.out)


@pytest.mark.timing  # a real (short) wall-clock wait
async def test_no_answer_times_out_with_an_honest_line() -> None:
    r = Rig()
    r.sender._result_wait_s = 0.01
    done = await r.sender.deliver(await r.ready())
    assert done.status == act_send.NO_ANSWER and "it may have acted" in r.out[-2]


async def test_the_result_timeout_covers_the_clients_worst_case() -> None:
    """Rev 2 V3: TTL (time to reach the effect gate) + the launch wait + 1 s margin."""
    assert RESULT_TIMEOUT_S >= TICKET_TTL_NS / 1e9 + act_send.LAUNCH_WAIT_S + 1.0


@pytest.mark.timing  # a real (short) wall-clock wait
async def test_halt_resolves_a_pending_wait_at_once() -> None:
    r = Rig()

    async def halt_soon() -> None:
        await asyncio.sleep(0)
        r.sender.halt()

    task = asyncio.ensure_future(halt_soon())
    done = await asyncio.wait_for(r.sender.deliver(await r.ready()), 1.0)
    await task
    assert done.status == "deny.stopped" and "result: stopped; it may have acted before the stop" in r.out


@pytest.mark.timing  # a real (short) wall-clock wait
async def test_a_result_from_another_agent_is_not_taken() -> None:
    def answer(r: Rig, a: Act) -> None:
        r.sender.results.deliver(result_message(a, agent="agt_2"))

    r = Rig(answer)
    r.sender._result_wait_s = 0.01
    done = await r.sender.deliver(await r.ready())
    assert done.status == act_send.NO_ANSWER and r.sender.results.foreign == 1


async def test_unknown_and_duplicate_results_are_dropped() -> None:
    results = ActResults()
    r = Rig()
    done = await r.ready()
    assert done.act is not None
    results.deliver(result_message(done.act))
    assert results.dropped == 1
    future = results.expect(done.act.agent, done.act.body.action_id)
    results.deliver(result_message(done.act))
    results.deliver(result_message(done.act))
    assert future.done() and results.dropped == 2


async def test_anything_but_ready_passes_through() -> None:
    r = Rig()
    held = Dispatched(None, "held")
    assert await r.sender.deliver(held) is held and r.written == [] and r.out == []


async def test_end_turn_clears_the_outbox() -> None:
    """Security review LOW 9 (contract § 1.2): an act built and never sent can't go out in a later turn."""
    from hc.core.refs import AppRef
    from hc.session.session import Session
    from hc.session.stop import StopSwitch

    r = Rig()
    done = await r.ready()
    assert len(r.outbox) == 1 and done.act is not None
    session = Session(target=AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes"),
                      self_bundle_ids=frozenset(), emit=lambda _: None, stop=StopSwitch(),
                      acts=r.sender)  # fmt: skip
    session.end_turn()
    assert len(r.outbox) == 0
