"""Runtime drivers for the action-path guardrail (F048): each registered path, end to end, with fakes.

A driver runs one F030 turn (`unit.session.run_support.turn`):
- FakeLink stands in for the client, and a scripted FakeProvider for the model;
- the session's real Gate and shown-view resolver decide, under a real TicketKeys session key;
- confirm-class decisions go through the real ConfirmQueue, with a ScriptedPrompter and a FakeAsyncClock.

`drive_confirm` is the stand-in for the F068/F036 wiring, as in tests/redteam/support.py. A `wired` case
(F183) runs the production wiring instead: `run_once` hands the `held` result to `LiveConfirm.resolve`.
Either way, only a ConfirmedDecision returned by `queue.confirm` reaches `Session.submit_confirmed`.

Live is set on the session's pre-built GateContext. The session's own dispatcher is armed by replacing its
`_armed` callable; that is the test stand-in for F036, and production Session stays `_never` (tested).

Spies call through and return the real result: Gate.decide, Session.submit / submit_confirmed, `confirmed`,
`_act_from_ticket` and `TicketIssuer.issue`. `assert_every_act_gated` then checks every act against them.
"""

import asyncio
import dataclasses
import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest

import hc.act.dispatcher as dispatcher_module
import hc.session.confirm as confirm_module
from guardrails.action_paths import ActionPath
from hc.act.dispatcher import Dispatched
from hc.act.journal import UndoJournal
from hc.app.confirm_tier import pop_up_tier
from hc.cli.out_hold import OutputHold
from hc.core.action import Action
from hc.core.clock import FakeClock
from hc.safety import ledger
from hc.safety.gate import Gate, GateDecision, Mode, Outcome, allowed_live
from hc.safety.stages import default_stages
from hc.safety.tickets import ConfirmedDecision, GateTicket, TicketIssuer, TicketKeys
from hc.safety.tiers import tier_for
from hc.session import undo_step
from hc.session.act_send import ActSender
from hc.session.confirm import COUNTDOWN_S, ConfirmQueue, ConfirmRequest
from hc.session.live_confirm import LiveConfirm
from hc.session.run_once import TurnIO
from hc.session.session import CLI_RUN_PROFILE, Session
from hc.session.stop import StopSwitch
from hc.wire.act import ActResultBody
from hc.wire.codec import Act, ActResult, Envelope, dump, parse
from hc.wire.outbox import ActOutbox
from unit.act.journal_support import make_act
from unit.safety.ticket_support import reference_verify
from unit.session.run_support import NOTES, FakeLink, Turn, element, lines, observation, turn
from unit.session.support import HANG, FakeAsyncClock, ScriptedPrompter, settle

SUBMIT, CONFIRMED = "submit", "submit_confirmed"
YES, NO, ENTER = b"y\n", b"n\n", b"\n"
SENDS_ON = dataclasses.replace(CLI_RUN_PROFILE, sends=True)
CONFIRMS = frozenset({Outcome.CONFIRM_MUST, Outcome.CONFIRM_HEADS_UP})
OUTSIDE = "an act was built outside a registered path"
FIX = "Fix: route it through a registered Session entry (tests/guardrails/action_paths.py, F048)"
REAL_DECIDE, REAL_INIT = Gate.decide, Gate.__init__  # captured at import (Rev 3 MEDIUM 2, Rev 4 item 3)


def assert_real_gate(session: Session) -> None:
    """The gate is the real one: Gate.decide unpatched, and no instance override on this session's gate."""
    decide = Gate.decide
    assert decide is REAL_DECIDE, "Gate.decide was replaced"
    assert (decide.__module__, decide.__qualname__) == ("hc.safety.gate", "Gate.decide"), "Gate.decide moved"
    assert type(session.gate) is Gate and "decide" not in vars(session.gate), "Gate.decide overridden"
    init = Gate.__init__
    assert init is REAL_INIT, "Gate.__init__ was replaced"
    assert (init.__module__, init.__qualname__) == ("hc.safety.gate", "Gate.__init__"), "Gate.__init__ moved"
    stages = [type(stage) for stage in session.gate._stages]
    assert stages == [type(stage) for stage in default_stages()], (
        "the gate's stages differ from default_stages()"
    )


ROWS = [
    element("e5", "AXButton", "Send"),  # always_confirm.send: confirm_must
    element("e8", "AXButton", "Bold"),  # a plain button: allowed
    element("e10", "AXButton", "Archive"),  # reversible change: heads-up (F044, restored here since F187)
]


@dataclass(frozen=True)
class Case:
    label: str
    script: tuple[str, ...]
    acts: int  # acts the path must produce, Live and armed
    answers: tuple[object, ...] = ()
    during: str | None = None  # while the prompt is up: "expire" (run out the countdown) or "stop"
    repeat: int = 1  # submit the same ConfirmedDecision this many times
    wired: bool = False  # F183: the real hc run wiring (LiveConfirm in the turn) instead of drive_confirm
    off_stage: bool = False  # F053: the turn's first observation says off_stage (the bring-forward path)
    pop_up: bool = False  # F153: the wired card uses the app pop-up's tier policy (heads-up counts down)
    undo: bool = False  # F063: no turn; `undo_last` takes back one journaled insert


DRIVERS: dict[str, tuple[Case, ...]] = {
    "planner": (Case("allow, confirm, unknown ref, malformed", ("tap e8", "tap e5", "tap e99", "tap ("), 1,
                     answers=(NO,)),),
    "confirm_yes": (Case("yes", ("tap e5",), 1, answers=(YES,), wired=True),
                    Case("yes, stand-in", ("tap e5",), 1, answers=(YES,))),
    "confirm_now": (Case("now", ("tap e10",), 1, answers=(YES,)),
                    Case("now, pop-up wiring", ("tap e10",), 1, answers=(YES,), wired=True, pop_up=True),
                    Case("expiry", ("tap e10",), 1, answers=(HANG,), during="expire")),
    # F053: off stage -> one gated bring_forward (no sender in the rig: it ends `ready`, nothing is sent)
    "bring_forward": (Case("off stage, allow", ("tap e8",), 1, off_stage=True),),
    # F063: one applied insert in e7 (the observation fixture's focused text area), then undo_last
    "undo": (Case("undo an applied insert", (), 1, undo=True),),
}  # fmt: skip
FAILURES = (
    Case("declined", ("tap e5",), 0, answers=(NO,)),
    Case("cancelled", ("tap e5",), 0, answers=(b"maybe\n",)),
    Case("heads-up cancelled before expiry", ("tap e10",), 0, answers=(ENTER,)),
    Case("stop mid-confirm", ("tap e5",), 0, answers=(HANG,), during="stop"),
    Case("same grant twice", ("tap e5",), 1, answers=(YES,), repeat=2),
)


@dataclass
class Log:
    key: str
    decisions: list[tuple[str, GateDecision]] = field(default_factory=list)  # (action id, decision)
    grants: list[ConfirmedDecision] = field(default_factory=list)
    submits: list[tuple[str, Action, Dispatched]] = field(default_factory=list)  # (entry, action, result)
    built: list[Act] = field(default_factory=list)
    minted: list[GateTicket] = field(default_factory=list)
    client: list[Any] = field(default_factory=list)  # every message the FakeClient received
    errors: list[BaseException] = field(default_factory=list)


@dataclass
class Rig:
    session: Session
    keys: TicketKeys
    log: Log
    case: Case
    queue: ConfirmQueue
    clock: FakeAsyncClock

    def live_confirm(self) -> LiveConfirm | None:
        """F183: the production card path for a wired case (the rig's queue, clock and session)."""
        if not self.case.wired:
            return None
        tier = {"tier": pop_up_tier} if self.case.pop_up else {}
        return LiveConfirm(self.queue, self.session, armed=self.session._dispatcher.armed_now,
                           out=OutputHold(_write), clock=self.clock, **tier)  # fmt: skip

    async def drive_confirm(self, action: Action, result: Dispatched) -> None:
        if self.case.wired:  # the real wiring answers instead (run_once → LiveConfirm.resolve)
            return
        d = result.decision
        if d is None or d.mode is not Mode.LIVE or d.outcome not in CONFIRMS:
            return
        request = ConfirmRequest(agent=action.agent, app=d.app, target_label="", action=action,
                                 action_id=d.action_id, decision_id=d.decision_id, rule_ids=d.rule_ids,
                                 turn_id=action.turn, tier=tier_for(d))  # type: ignore[arg-type]  # fmt: skip
        self.session.hold()
        try:
            task = asyncio.create_task(
                self.queue.confirm(d, request, self.session.claims, waited=self.session.mark_waited)
            )
            await settle()
            if self.case.during == "expire":
                self.clock.advance(COUNTDOWN_S)
            elif self.case.during == "stop":
                self.queue.cancel_all()
            await settle()
            outcome = await task
        finally:
            self.session.release_hold()
        if type(outcome) is ConfirmedDecision:
            for _ in range(self.case.repeat):
                await self.session.submit_confirmed(outcome, action)


def _write(stream: Any, line: str) -> None:
    stream.write(line + "\n")


def missing_drivers(paths: tuple[ActionPath, ...], drivers: dict[str, tuple[Case, ...]]) -> list[str]:
    return [f"registered path `{p.name}` has no runtime driver. Fix: add DRIVERS[{p.driver!r}] in "
            "tests/guardrails/action_path_drivers.py (docs/sprints/F048.md)"
            for p in paths if not drivers.get(p.driver)]  # fmt: skip


def new_session(keys: TicketKeys | None = None, printed: list[str] | None = None,
                acts: ActSender | None = None) -> Session:  # fmt: skip
    sink: list[str] = [] if printed is None else printed
    stop = StopSwitch()
    return Session(target=NOTES, self_bundle_ids=frozenset(), emit=sink.append,
                   tickets=keys.issuer() if keys else None, clock=FakeClock(), ui_language="en",
                   stop=stop, acts=acts)  # fmt: skip


class UndoClient:
    """F063: the undo driver's client side of the ActSender: records each act, answers it verified."""

    def __init__(self) -> None:
        self.acts: list[Any] = []
        self.sender: ActSender | None = None

    async def send(self, message: Any) -> None:
        self.acts.append(message)
        assert self.sender is not None and self.sender.outbox.take(message)
        body = ActResultBody(action_id=message.body.action_id, status="verified", reason=None, ax_error=None,
                             readback=None, act_us=900, verify_us=100, range=None)  # fmt: skip
        self.sender.results.deliver(ActResult(v=1, id="msg_undoresult01", agent=message.agent, ts_ns=1,
                                              type="act_result", body=body))  # fmt: skip


def undo_sender(client: UndoClient) -> ActSender:
    """A sender whose journal holds one applied insert of " note" at the end of e7's value."""
    journal = UndoJournal()
    sender = ActSender(send=client.send, stopped=lambda: False, clock=FakeClock(), outbox=ActOutbox(),
                       arm_id=lambda: "msg_testarm00001", emit=lambda _: None, journal=journal)  # fmt: skip
    client.sender = sender
    journal.record(make_act(text=" note", action_id="act_typed1", agent="agt_cli"), 1)
    assert journal.settle("agt_cli", "act_typed1", "applied", (15, 5)) is not None
    return sender


def restore_heads_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """F187: no default rule makes a heads-up any more (ADR 0055), but its code stays guarded. These paths put
    the F044 heads-up back for a reversible change (e10 "Archive") so the heads-up path is still exercised."""
    from hc.safety.risk import REVERSIBLE, RiskStage

    real = RiskStage._heads_up

    def heads_up(self: RiskStage, *args: Any) -> list[tuple[Outcome, str, str]]:
        return [
            (Outcome.CONFIRM_HEADS_UP, rule, why) for _, rule, why in real(self, *args) if rule == REVERSIBLE
        ]

    monkeypatch.setattr(RiskStage, "_heads_up", heads_up)


def rig(monkeypatch: pytest.MonkeyPatch, case: Case, *, live: bool = True, armed: bool = True) -> Rig:
    keys = TicketKeys()
    log = Log(keys.new_session())
    printed: list[str] = []
    undo_client = UndoClient() if case.undo else None
    session = new_session(keys, printed, undo_sender(undo_client) if undo_client else None)
    session.undo_client = undo_client  # type: ignore[attr-defined]
    assert_real_gate(session)
    session.printed = printed  # type: ignore[attr-defined]  # run_support.turn prints here
    session.ctx = dataclasses.replace(
        session.ctx, labels=SENDS_ON, mode=Mode.LIVE if live else Mode.REHEARSAL
    )
    if armed:
        monkeypatch.setattr(session._dispatcher, "_armed", lambda: True)  # the F036 stand-in
        monkeypatch.setattr(session._dispatcher, "_arm_id", lambda: "msg_testarm00001")  # F049
    restore_heads_up(monkeypatch)
    clock = FakeAsyncClock()
    r = Rig(session, keys, log, case, ConfirmQueue(ScriptedPrompter(list(case.answers)), clock=clock), clock)
    _spy(monkeypatch, r)
    return r


def _spy(monkeypatch: pytest.MonkeyPatch, r: Rig) -> None:
    session, log = r.session, r.log
    real_submit, real_confirmed_submit = session.submit, session.submit_confirmed
    real_decide, real_confirmed = session.gate.decide, confirm_module.confirmed
    real_make, real_issue = dispatcher_module._act_from_ticket, TicketIssuer.issue
    real_bring = dispatcher_module.message_from_ticket

    async def submit(action: Action) -> Dispatched:
        result = await real_submit(action)
        log.submits.append((SUBMIT, action, result))
        try:
            await r.drive_confirm(action, result)
        except Exception as error:  # the driver's own failure: re-raised after the turn
            log.errors.append(error)
        return result

    async def submit_confirmed(grant: ConfirmedDecision, action: Action) -> Dispatched:
        result = await real_confirmed_submit(grant, action)
        log.submits.append((CONFIRMED, action, result))
        return result

    async def decide(action: Action, ctx: Any) -> Any:
        decision = await real_decide(action, ctx)
        log.decisions.append((str(action.id), decision))
        return decision

    def confirmed(*args: Any, **kwargs: Any) -> ConfirmedDecision:
        made = real_confirmed(*args, **kwargs)
        log.grants.append(made)
        return made

    def make(*args: Any, **kwargs: Any) -> Act:
        act = real_make(*args, **kwargs)
        log.built.append(act)
        return act

    def bring(*args: Any, **kwargs: Any) -> Any:
        message = real_bring(*args, **kwargs)
        log.built.append(message)
        return message

    def issue(self: TicketIssuer, *args: Any, **kwargs: Any) -> GateTicket:
        ticket = real_issue(self, *args, **kwargs)
        log.minted.append(ticket)
        return ticket

    monkeypatch.setattr(session, "submit", submit)
    monkeypatch.setattr(session, "submit_confirmed", submit_confirmed)
    monkeypatch.setattr(session.gate, "decide", decide)
    monkeypatch.setattr(confirm_module, "confirmed", confirmed)
    monkeypatch.setattr(dispatcher_module, "_act_from_ticket", make)
    monkeypatch.setattr(dispatcher_module, "message_from_ticket", bring)
    monkeypatch.setattr(TicketIssuer, "issue", issue)


class _OffStageFirst(FakeLink):
    """F053: the first observe answers off_stage (verified pid), every later one the rig's screen."""

    async def send(self, message: Any) -> None:
        if self.observes == 0 and getattr(message, "type", None) == "observe":
            self.sent.append(message)
            self.observes += 1
            await self.inbox.handle(observation(name="observation--off-stage"))
            return
        await super().send(message)


async def play_undo(r: Rig) -> Any:
    """F063: the undo path, driven through its one production entry (`undo_last`)."""
    link = FakeLink(observation())
    io = TurnIO(send=link.send, inbox=link.inbox, lost=link.lost, clock=FakeClock(), timing=None,
                out=r.session.printed.append, err=lambda _: None)  # type: ignore[attr-defined]  # fmt: skip
    await undo_step.undo_last(r.session, io, grace_s=0.2)
    client: UndoClient = r.session.undo_client  # type: ignore[attr-defined]
    r.log.client = [*link.sent, *client.acts]
    if r.log.errors:
        raise r.log.errors[0]
    return SimpleNamespace(link=link)


async def play(r: Rig) -> Turn:
    if r.case.undo:
        return await play_undo(r)  # type: ignore[no-any-return]
    link = _OffStageFirst(observation(elements=ROWS)) if r.case.off_stage else None
    run = await turn(lines(*r.case.script), session=r.session, reply=observation(elements=ROWS),
                     confirm=r.live_confirm(), link=link)  # fmt: skip
    r.log.client = list(run.link.sent)
    if r.log.errors:
        raise r.log.errors[0]
    return run


def ready(log: Log) -> list[tuple[str, Action, Dispatched]]:
    return [
        (entry, a, done)
        for entry, a, done in log.submits
        if done.act is not None or done.bring is not None or done.ticket is not None
    ]


def assert_every_act_gated(log: Log) -> None:
    """Every act produced has a recorded gate decision and a valid ticket, through a registered entry."""
    results = [done for _, _, done in log.submits]
    for act in log.built:
        assert sum(done.act is act or done.bring is act for done in results) == 1, f"{OUTSIDE}. {FIX}"
    for ticket in log.minted:
        assert sum(done.ticket is ticket for done in results) == 1, (
            f"a ticket was minted outside a path. {FIX}"
        )
    decided = {d.decision_id: (action_id, d) for action_id, d in log.decisions}
    granted = {g.decision.decision_id for g in log.grants}
    seen_decisions: set[str] = set()
    seen_tickets: set[str] = set()
    for entry, action, done in ready(log):
        ticket, act = done.ticket, done.act or done.bring  # F053: a bring_forward is checked like an act
        kind = "bring_forward" if done.bring is not None else "act"
        assert done.event == "ready" and act is not None, f"an act or ticket on a non-ready event. {FIX}"
        assert type(ticket) is GateTicket and ticket.kind == kind, f"an act without a gate ticket. {FIX}"
        assert ticket.action_id == str(action.id), f"the ticket is for another action. {FIX}"
        assert ticket.decision_id not in seen_decisions, "one gate decision produced two acts"
        assert ticket.ticket not in seen_tickets, "one ticket on two acts"
        seen_decisions.add(ticket.decision_id)
        seen_tickets.add(ticket.ticket)
        assert ticket.decision_id in decided, f"no gate decision recorded for this act. {FIX}"
        action_id, decision = decided[ticket.decision_id]
        assert action_id == str(action.id), f"the gate decided another action. {FIX}"
        if entry == SUBMIT:
            assert allowed_live(decision) and done.decision is decision, "an act without a Live allow"
        else:
            assert ticket.decision_id in granted, "a confirmed act without the queue's ConfirmedDecision"
        record = ledger.peek(ticket.decision_id)
        assert record is not None and kind in record.used, "the gate's decision record wasn't consumed"
        assert act.body.ticket == ticket.ticket and act.agent == str(action.agent.id) == ticket.agent
        assert reference_verify(log.key, json.loads(dump(act))), "the act's ticket doesn't verify"
    _client_acts(log)


def _client_acts(log: Log) -> None:
    """Every client message is a parsed wire model; each produced act reaches the client at most once."""
    unsent = [dump(m) for _, _, done in ready(log) for m in (done.act, done.bring) if m is not None]
    for message in log.client:
        assert isinstance(message, Envelope), f"a client message is not a parsed wire message. {FIX}"
        line = dump(message)  # type: ignore[arg-type]
        assert parse(line) == message, "a client message is not a parsed wire message"
        if message.type in ("act", "bring_forward"):
            assert line in unsent, f"{OUTSIDE} (client: unknown or repeated act). {FIX}"
            unsent.remove(line)
