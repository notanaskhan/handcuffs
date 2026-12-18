"""F062 (docs/sprints/F062.md § 3.3, § 5 I5, Rev 2 R2/R3/R7, Rev 3 S1/S3): ActSender journals every text act.

The entry is recorded before the write, with no await between, and settled exactly once: from F061's
`classify(...).effect` when a result comes back, `not_applied` when the act was never written, `uncertain`
when it may have been (a raising send, a cancel, an error after the write). FakeClock and a fake send only.
"""

import asyncio
import json
from typing import Any

import pytest

from hc.act.dispatcher import Dispatched, Dispatcher
from hc.act.journal import APPLIED, NOT_APPLIED, PENDING, PER_AGENT_CAP, UNCERTAIN, UndoJournal
from hc.core.action import Verb
from hc.core.clock import FakeClock
from hc.core.refs import AppRef
from hc.safety.gate import Gate, Outcome
from hc.safety.tickets import TICKET_TTL_NS, TicketKeys
from hc.session import act_journal, act_send
from hc.session.act_send import RESULT_TIMEOUT_S, ActSender
from hc.session.session import Session
from hc.session.stop import StopSwitch
from hc.wire.codec import Act, Message
from hc.wire.outbox import ActOutbox
from unit.act.journal_support import CANARY, leaks, make_act, result, utf16_len
from unit.safety.binding import ARM_ID
from unit.safety.ticket_support import Fixed, act, live_ctx

pytestmark = pytest.mark.asyncio
TEXT = "más 😀"  # 6 UTF-16 units


class Rig:
    """A Live dispatcher (fixed ALLOW gate) and an ActSender with a journal; `answer` runs inside send."""

    def __init__(self, answer: Any = None, *, raises: BaseException | None = None,
                 journal: UndoJournal | None = None) -> None:  # fmt: skip
        self.clock = FakeClock()
        self.outbox = ActOutbox()
        self.out: list[str] = []
        self.written: list[Message] = []
        self.stopped = False
        self.seen: list[Any] = []  # journal entries at the moment send was called
        self.answer, self.raises = answer, raises
        self.gate_open = asyncio.Event()
        self.hold = False
        self.spans: list[dict[str, Any]] = []
        keys = TicketKeys()
        keys.new_session()
        self.journal = journal if journal is not None else UndoJournal()
        self.dispatcher = Dispatcher(Gate([Fixed(Outcome.ALLOW)]), emit=self.out.append,
                                     tickets=keys.issuer(), armed=lambda: True, clock=self.clock,
                                     stopped=lambda: self.stopped, outbox=self.outbox,
                                     arm_id=lambda: ARM_ID)  # fmt: skip
        self.sender = ActSender(send=self.send, stopped=lambda: self.stopped, clock=self.clock,
                                outbox=self.outbox, arm_id=lambda: ARM_ID, emit=self.out.append,
                                timeout_s=RESULT_TIMEOUT_S, timing=self, journal=self.journal)  # fmt: skip

    def span(self, **kw: Any) -> None:
        self.spans.append(kw)

    async def send(self, message: Message) -> None:
        assert isinstance(message, Act)
        self.seen.append((self.journal.entries(message.agent), self.sender._written))
        if self.hold:
            await self.gate_open.wait()
        if self.raises is not None:
            raise self.raises
        assert self.outbox.take(message)
        self.written.append(message)
        if self.answer is not None:
            self.answer(self, message)

    async def ready(self, text: str = TEXT, verb: Verb = Verb.PUT) -> Dispatched:
        action = act(verb, "e1", text=text, at="end") if verb is Verb.PUT else act(verb)
        done = await self.dispatcher.dispatch(action, live_ctx())
        assert done.event == "ready" and done.act is not None
        return done

    def entry(self) -> Any:
        [only] = self.journal.entries("agt_1")
        return only

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.out if line.startswith("{")]


def answering(status: str, reason: str | None = None, *, act_us: int | None = 1200,
              range_: tuple[int, int] | None = None) -> Any:  # fmt: skip
    def answer(r: Rig, a: Act) -> None:
        r.sender.results.deliver(result(a, status, reason, act_us=act_us, range_=range_))

    return answer


async def test_entry_recorded_before_send() -> None:
    """T1 (step 1): the entry exists, pending, when send is called; it carries what the act carries."""
    r = Rig(answering("verified", range_=(5, 6)))
    done = await r.sender.deliver(await r.ready())
    [(entries, written)] = r.seen
    [entry] = entries
    a = r.written[0]
    assert isinstance(a, Act) and entry.status == PENDING and entry.location is None
    assert (entry.action_id, entry.agent, entry.bundle_id, entry.pid, entry.fingerprint, entry.op) == (
        a.body.action_id, a.agent, a.body.app.bundle_id, a.body.app.pid, a.body.target.fingerprint,  # type: ignore[union-attr]
        "insert")  # fmt: skip
    assert entry.new_text == TEXT and written is not None  # F061 LOW: the slot is set before the write
    assert done.status == "verified" and r.entry().status == APPLIED


async def test_record_refused_nothing_sent() -> None:
    """T2 / I6: a journal latched to another app refuses the act; it is never written."""
    r = Rig(answering("verified"), journal=UndoJournal(private_app="com.apple.Safari"))
    out = await r.sender.deliver(await r.ready())
    assert r.seen == [] and r.written == [] and len(r.outbox) == 0 and out.event == "denied"
    assert r.out[-2] == "denied: act.journal_refused  (not sent)"
    assert r.records()[-1]["rule_ids"] == ["act.journal_refused"]


async def test_any_record_exception_means_no_send(monkeypatch: pytest.MonkeyPatch) -> None:
    """T32 (Rev 2 R3): not only JournalRefused."""
    r = Rig(answering("verified"))

    def boom(*_: Any) -> None:
        raise ValueError(CANARY)

    monkeypatch.setattr(r.journal, "record", boom)
    out = await r.sender.deliver(await r.ready())
    assert r.seen == [] and out.event == "denied" and r.out[-2] == "denied: act.journal_refused  (not sent)"
    assert all(leaks(line) == [] for line in r.out)


async def test_a_full_journal_refuses_the_act() -> None:
    """T33: 32 pending entries planted; the next act is not sent."""
    r = Rig(answering("verified"))
    for i in range(PER_AGENT_CAP):
        r.journal.record(make_act(agent="agt_1", action_id=f"act_p{i}"), i)
    out = await r.sender.deliver(await r.ready())
    assert r.seen == [] and out.event == "denied" and r.out[-2] == "denied: act.journal_refused  (not sent)"


NOT_APPLIED_ROWS = [
    ("refused", "stale", None),
    ("refused", "expired", None),
    ("refused", "focus_changed", None),
    ("failed", "stale", None),
    ("failed", "unsupported", None),
    ("failed", "no_effect", None),  # the re-read no_effect: no text written
    ("failed", "ax_error", None),  # the range write's error
    ("failed", "timeout", None),
    ("failed", "mismatch", None),  # Rev 3 S1 (T38): F061 effect none
    ("failed", "stale", 900),  # Rev 3 S1: F061 "guarantee no change" rows
    ("failed", "unsupported", 900),
]


@pytest.mark.parametrize(("status", "reason", "act_us"), NOT_APPLIED_ROWS)
async def test_settle_not_applied(status: str, reason: str, act_us: int | None) -> None:
    """T4 (step 2): failures that guarantee no text change."""
    r = Rig(answering(status, reason, act_us=act_us))
    done = await r.sender.deliver(await r.ready())
    assert done.status == status and r.entry().status == NOT_APPLIED
    assert r.records()[-1]["journal"] == NOT_APPLIED


UNCERTAIN_ROWS = [
    ("failed", "mismatch", 900, None),
    ("failed", "no_effect", 900, None),  # the read-back no_effect (F184's trigger)
    ("failed", "ax_error", 900, None),
    ("failed", "timeout", 900, None),
    ("unverifiable", None, 900, None),
    ("verified", None, 900, None),  # no range proven
    ("verified", None, 900, (5, 5)),  # a length that disagrees
    ("verified", None, None, (5, 6)),  # Rev 3 S3: act_us null -> F061 inconsistent, effect maybe
]


@pytest.mark.parametrize(("status", "reason", "act_us", "rng"), UNCERTAIN_ROWS)
async def test_settle_uncertain(status: str, reason: str | None, act_us: int | None,
                                rng: tuple[int, int] | None) -> None:  # fmt: skip
    """T5 / I10: anything that may have changed text is uncertain, never not_applied or applied."""
    r = Rig(answering(status, reason, act_us=act_us, range_=rng))
    await r.sender.deliver(await r.ready())
    assert r.entry().status == UNCERTAIN and r.entry().location is None


async def test_verified_without_act_us_is_uncertain_and_the_control_is_applied() -> None:
    """Rev 3 S3.1 (T5 explicit row, kills M31): verified, act_us null, 'más 😀', range (11, 6)."""
    r = Rig(answering("verified", act_us=None, range_=(11, 6)))
    await r.sender.deliver(await r.ready(TEXT))
    assert r.entry().status == UNCERTAIN and r.entry().location is None
    control = Rig(answering("verified", act_us=1200, range_=(11, 6)))
    await control.sender.deliver(await control.ready(TEXT))
    entry = control.entry()
    assert (entry.status, entry.location, entry.length, entry.old_text) == (APPLIED, 11, 6, "")


async def test_settle_applied() -> None:
    """T6."""
    r = Rig(answering("verified", range_=(11, utf16_len(TEXT))))
    await r.sender.deliver(await r.ready())
    assert (r.entry().status, r.entry().location, r.entry().length) == (APPLIED, 11, 6)


async def test_halt_while_waiting_is_uncertain() -> None:
    r = Rig()

    async def halt_soon() -> None:
        await asyncio.sleep(0)
        r.sender.halt()

    task = asyncio.ensure_future(halt_soon())
    await asyncio.wait_for(r.sender.deliver(await r.ready()), 1.0)
    await task
    assert r.entry().status == UNCERTAIN


@pytest.mark.timing  # a real (short) wall-clock wait
async def test_no_answer_is_uncertain() -> None:
    r = Rig()
    r.sender._result_wait_s = 0.01
    done = await r.sender.deliver(await r.ready())
    assert done.status == act_send.NO_ANSWER and r.entry().status == UNCERTAIN


async def test_a_stop_before_the_write_is_not_applied() -> None:
    """T31."""
    r = Rig(answering("verified"))
    done = await r.ready()
    r.stopped = True
    out = await r.sender.deliver(done)
    assert r.seen == [] and out.event == "denied" and r.entry().status == NOT_APPLIED


async def test_an_expired_ticket_is_not_applied() -> None:
    r = Rig(answering("verified"))
    done = await r.ready()
    r.clock.advance(TICKET_TTL_NS + 1)
    await r.sender.deliver(done)
    assert r.seen == [] and r.entry().status == NOT_APPLIED


async def test_a_raising_send_is_uncertain_and_clears_the_written_slot() -> None:
    """T29 and the F061 LOW: the slot is cleared when the send fails; take_written has nothing."""
    r = Rig(raises=OSError("gone"))
    out = await r.sender.deliver(await r.ready())
    assert out.event == "denied" and r.entry().status == UNCERTAIN
    assert r.sender.take_written() is None


async def test_a_cancel_during_send_is_uncertain_and_propagates() -> None:
    """T27 (R2, kills M24); the F061 hook hands the written act back once."""
    r = Rig(answering("verified"))
    r.hold = True
    task = asyncio.ensure_future(r.sender.deliver(await r.ready()))
    while not r.seen:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert r.entry().status == UNCERTAIN
    assert r.sender.take_written() is not None and r.sender.take_written() is None


async def test_a_cancel_during_the_wait_is_uncertain_and_propagates() -> None:
    """T28."""
    r = Rig()  # writes, never answers
    task = asyncio.ensure_future(r.sender.deliver(await r.ready()))
    while not r.written:
        await asyncio.sleep(0)
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert r.entry().status == UNCERTAIN
    assert r.sender.take_written() is not None and r.sender.take_written() is None


async def test_an_error_after_the_wait_is_uncertain_and_reraises(monkeypatch: pytest.MonkeyPatch) -> None:
    """T30."""
    r = Rig(answering("verified", range_=(0, 6)))

    def boom(*_: Any) -> str:
        raise RuntimeError("injected")

    monkeypatch.setattr(act_journal, "journal_status", boom)
    with pytest.raises(RuntimeError):
        await r.sender.deliver(await r.ready())
    assert r.entry().status == UNCERTAIN


async def test_a_foreign_result_never_settles_the_entry() -> None:
    """T12 (sender half): agent b's answer for a's action id is dropped; a's own answer settles it."""

    def answer(r: Rig, a: Act) -> None:
        r.sender.results.deliver(result(a, "refused", "stale", agent="agt_2"))
        assert r.entry().status == PENDING
        r.sender.results.deliver(result(a, "verified", range_=(0, 6)))

    r = Rig(answer)
    await r.sender.deliver(await r.ready())
    assert r.sender.results.foreign == 1 and r.entry().status == APPLIED and r.entry().agent == "agt_1"


async def test_non_text_acts_are_not_journaled_and_their_records_are_unchanged() -> None:
    r = Rig(answering("verified", range_=(0, 6)))
    await r.sender.deliver(await r.ready(verb=Verb.TAP))
    assert r.journal.entries("agt_1") == () and "journal" not in r.records()[-1]
    assert r.journal.range_unexpected == 1


async def test_spans_and_records_carry_no_text_and_no_range() -> None:
    """T11 / I4: only the closed `journal` value; no range numbers, no canary."""
    r = Rig(answering("verified", range_=(12345, utf16_len(CANARY))))
    await r.sender.deliver(await r.ready(CANARY))
    record = r.records()[-1]
    assert record["journal"] == APPLIED and not {"range", "location", "length"} & set(record)
    assert "12345" not in json.dumps(record) and r.spans
    assert all(leaks(json.dumps(span, ensure_ascii=False)) == [] for span in r.spans)
    assert all(leaks(line) == [] for line in r.out if line.startswith(("result", '{"event":"result')))


async def test_session_close_clears_the_journal_but_a_stop_does_not() -> None:
    """T16."""
    r = Rig(answering("verified", range_=(0, 6)))
    await r.sender.deliver(await r.ready())
    r.sender.halt()
    assert len(r.journal.entries("agt_1")) == 1  # undo after a stop is a use case
    session = Session(target=AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes"),
                      self_bundle_ids=frozenset(), emit=lambda _: None, stop=StopSwitch(),
                      acts=r.sender)  # fmt: skip
    await session.aclose()
    assert r.journal.entries("agt_1") == ()


async def test_the_journal_is_readable_for_f063() -> None:
    r = Rig()
    assert r.sender.journal is r.journal


async def test_the_journal_is_a_required_keyword() -> None:
    """Rev 2 R7: a sender can't be built without one."""
    with pytest.raises(TypeError):
        ActSender(stopped=lambda: False, clock=FakeClock(), outbox=ActOutbox(), arm_id=lambda: ARM_ID,  # type: ignore[call-arg]
                  emit=lambda _: None)  # fmt: skip
