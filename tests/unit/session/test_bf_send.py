"""F053 (contract Rev 1 § 1.4, Rev 3 § 3.5/3.9, mutants M7, M9, M14, M17, M18, M19): sending a bring-forward.

The real Dispatcher and issuer make the ticketed `bring_forward`; ActSender sends it with the act's rules
(stop and expiry synchronously before the write, outbox only, once), discloses it before the write, waits
`BRING_RESULT_TIMEOUT_S` for `bring_forward_done` in a map of its own, records one JSON result and one
`bring_forward` span with `focus_change`, and never keeps `home_bundle_id`. The Router delivers only answers
matching a pending wait.
"""

import asyncio
import json
from typing import Any

import pytest
from hc.act.journal import UndoJournal

from hc.act import bring_forward as bf
from hc.act.dispatcher import Dispatched, Dispatcher
from hc.core.clock import FakeClock
from hc.safety.gate import Gate, Outcome
from hc.safety.tickets import TICKET_TTL_NS, TicketError, TicketKeys
from hc.session.act_send import ActSender
from hc.session.observe_once import Inbox
from hc.session.router import Router
from hc.session.stop import StopSwitch
from hc.wire.codec import BringForward, Message
from hc.wire.outbox import ActOutbox
from unit.safety.binding import ARM_ID
from unit.safety.ticket_support import Fixed, focus_act, live_ctx
from unit.session.bf_support import HOME_CANARY, back, done
from unit.session.run_support import Spans

pytestmark = pytest.mark.asyncio


class Rig:
    def __init__(self, answer: Any = "ok", *, overlay: bool = False, raises: bool = False) -> None:
        self.clock = FakeClock()
        self.outbox = ActOutbox()
        self.out: list[str] = []
        self.written: list[Message] = []
        self.stopped = False
        self.answer, self.raises = answer, raises
        self.spans = Spans()
        keys = TicketKeys()
        keys.new_session()
        self.dispatcher = Dispatcher(Gate([Fixed(Outcome.ALLOW)]), emit=self.out.append,
                                     tickets=keys.issuer(), armed=lambda: True, clock=self.clock,
                                     stopped=lambda: self.stopped, outbox=self.outbox,
                                     arm_id=lambda: ARM_ID)  # fmt: skip
        self.sender = ActSender(send=self.send, stopped=lambda: self.stopped, clock=self.clock,
                                outbox=self.outbox, arm_id=lambda: ARM_ID, emit=self.out.append,
                                timing=self.spans, overlay=overlay, journal=UndoJournal())  # fmt: skip

    async def send(self, message: Message) -> None:
        if message.type == "bring_forward":
            self.out.append("<write>")
            if self.raises:
                raise ConnectionError("gone")
            assert self.outbox.take(message), "only an outbox bring_forward, once"
        self.written.append(message)
        if message.type == "bring_forward" and self.answer is not None:
            answer = self.answer(message) if callable(self.answer) else done(message.body.action_id)
            self.sender.bring_results.deliver(answer.model_copy(update={"agent": message.agent}))

    async def ready(self) -> Dispatched:
        d = await self.dispatcher.dispatch(focus_act(), live_ctx())
        assert d.event == "ready" and d.bring is not None and d.act is None
        return d

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.out if line.startswith("{")]


def test_wait_constants() -> None:
    assert 800 <= bf.BRING_WAIT_MS <= 2000
    assert bf.BRING_RESULT_TIMEOUT_S >= bf.BRING_WAIT_MS / 1000 + 1.2
    assert bf.BRING_BACK_TIMEOUT_S >= 0.65 + 1.2


async def test_message_from_ticket_only_bring_forward() -> None:
    r = Rig()
    d = await r.ready()
    assert isinstance(d.bring, BringForward) and d.bring.body.hold is True
    assert (
        d.bring.body.wait_ms == bf.BRING_WAIT_MS and d.ticket is not None and d.ticket.kind == "bring_forward"
    )
    with pytest.raises(TicketError):
        bf.message_from_ticket(object(), "msg_aaaaaaaaaaaa", 1)  # type: ignore[arg-type]


async def test_written_once_disclosed_before_the_write() -> None:
    r = Rig()
    out = await r.sender.deliver(await r.ready())
    assert out.sent and out.status == "ok" and out.return_us == 0
    assert [m.type for m in r.written] == ["bring_forward"]
    write = r.out.index("<write>")
    disclosure = next(i for i, line in enumerate(r.out) if line.startswith("bringing Notes forward"))
    assert disclosure < write
    assert len(r.outbox) == 0


async def test_expired_bf_not_sent() -> None:
    r = Rig()
    d = await r.ready()
    r.clock.advance(TICKET_TTL_NS + 1)
    out = await r.sender.deliver(d)
    assert r.written == [] and out.event == "denied" and len(r.outbox) == 0


async def test_stop_before_write() -> None:
    r = Rig()
    d = await r.ready()
    r.stopped = True
    out = await r.sender.deliver(d)
    assert r.written == [] and out.event == "denied" and "<write>" not in r.out
    assert not any(line.startswith("bringing") for line in r.out)


async def test_stop_during_wait() -> None:
    r = Rig(answer=None)
    task = asyncio.create_task(r.sender.deliver(await r.ready()))
    for _ in range(50):
        await asyncio.sleep(0)
    r.sender.halt()
    out = await asyncio.wait_for(task, 2)
    assert out.status == "stopped"
    assert r.spans.rows[-1]["outcome"] == "stopped" and "focus_change" not in r.spans.rows[-1]


async def test_send_error_not_sent() -> None:
    r = Rig(raises=True)
    out = await r.sender.deliver(await r.ready())
    assert out.event == "denied" and "not sent: nothing was brought forward" in r.out


async def test_no_answer_after_window() -> None:
    r = Rig(answer=None)
    r.sender._bring_wait_s = 0.01
    out = await r.sender.deliver(await r.ready())
    assert out.status == "no_answer"
    span = r.spans.rows[-1]
    assert span["span"] == "bring_forward" and span["outcome"] == "timeout" and "focus_change" not in span


@pytest.mark.parametrize(("status", "reason", "return_us", "focus"), [
    ("ok", None, 0, True),
    ("ok", None, 41_000, True),
    ("refused", "unreachable", None, False),
    ("refused", "stopped", 12_000, True),
    ("timeout", None, 0, True),
    ("failed", None, None, False),
])  # fmt: skip
async def test_focus_change_follows_return_us(status: str, reason: str | None, return_us: int | None,
                                              focus: bool) -> None:  # fmt: skip
    r = Rig(answer=lambda m: done(m.body.action_id, status, reason=reason, return_us=return_us))
    out = await r.sender.deliver(await r.ready())
    assert out.status == status and out.reason == reason and out.return_us == return_us
    span = r.spans.rows[-1]
    assert span["span"] == "bring_forward" and span["focus_change"] is focus
    record = next(e for e in r.records() if e.get("event") == "bring_forward_result")
    assert record["focus_change"] is focus and record["status"] == status


async def test_home_bundle_id_dropped_on_receipt() -> None:
    r = Rig()
    out = await r.sender.deliver(await r.ready())
    assert HOME_CANARY not in "\n".join(r.out) + json.dumps(r.spans.rows) + repr(out)


@pytest.mark.parametrize("path", ["ok", "refused", "no_answer", "stop", "send_error"])
async def test_overlay_notice_cleared_on_every_path(path: str) -> None:
    answers: dict[str, Any] = {"ok": "ok", "refused": lambda m: done(m.body.action_id, "refused",
                                                                    reason="unreachable", return_us=None),
                               "no_answer": None, "stop": None, "send_error": "ok"}  # fmt: skip
    r = Rig(answer=answers[path], overlay=True, raises=path == "send_error")
    r.sender._bring_wait_s = 0.05
    d = await r.ready()
    if path == "stop":
        task = asyncio.create_task(r.sender.deliver(d))
        for _ in range(50):
            await asyncio.sleep(0)
        r.sender.halt()
        await task
    else:
        await r.sender.deliver(d)
    overlays = [m for m in r.written if m.type == "overlay"]
    assert len(overlays) == 2, path
    assert overlays[0].body.notice is not None and "Notes" in overlays[0].body.notice  # type: ignore[union-attr]
    assert overlays[1].body.notice is None  # type: ignore[union-attr]


async def test_overlay_notice_only_with_capability() -> None:
    r = Rig()
    await r.sender.deliver(await r.ready())
    assert not [m for m in r.written if m.type == "overlay"]


async def test_overlay_goes_before_the_checks() -> None:
    r = Rig(overlay=True)
    d = await r.ready()
    r.stopped = True
    await r.sender.deliver(d)
    assert [m.type for m in r.written] in (["overlay", "overlay"], [])  # never a bring_forward after a stop


async def test_act_result_never_ends_bf_wait() -> None:
    from unit.session.test_act_send import result_message

    r = Rig(answer=None)
    r.sender._bring_wait_s = 0.05
    d = await r.ready()
    task = asyncio.create_task(r.sender.deliver(d))
    for _ in range(20):
        await asyncio.sleep(0)
    fake_act: Any = type("A", (), {"body": type("B", (), {"action_id": d.bring.body.action_id})(),  # type: ignore[union-attr]
                                   "agent": "agt_1"})()  # fmt: skip
    r.sender.results.deliver(result_message(fake_act))
    out = await task
    assert out.status == "no_answer"


async def test_router_drops_unmatched_bring_answers() -> None:
    switch = StopSwitch()
    r = Rig(answer=None)
    router = Router(Inbox(stopped=switch.is_stopped), switch, clock=FakeClock(), acts=r.sender.results,
                    brings=r.sender.bring_results)  # fmt: skip
    results = r.sender.bring_results
    await router.handle(done("act_unknown1"))  # nobody waits
    await router.handle(back("act_unknown2"))
    future = results.expect("agt_1", "act_wanted1", "bring_forward")
    await router.handle(done("act_wanted1", agent="agt_other"))  # foreign agent
    await router.handle(back("act_wanted1", agent="agt_1"))  # the other kind for the same id
    assert not future.done()
    await router.handle(done("act_wanted1", agent="agt_1"))
    assert future.done()
    await router.handle(done("act_wanted1", agent="agt_1"))  # late duplicate
    assert results.dropped + results.foreign >= 5


async def test_overlay_notice_escapes_the_app_name() -> None:
    """Security review L1: the notice's app name goes through safe_text, like every printed name."""
    from hc.core.printable import safe_text
    from hc.core.refs import AppRef

    r = Rig(overlay=True)
    action = focus_act(AppRef(bundle_id="com.apple.Notes", pid=10, name="No\u202etes"))
    ctx = live_ctx()
    d = await r.dispatcher.dispatch(action, ctx)
    await r.sender.deliver(d)
    notice = next(m for m in r.written if m.type == "overlay").body.notice  # type: ignore[union-attr]
    assert notice is not None and "\u202e" not in notice and safe_text("No\u202etes") in notice
