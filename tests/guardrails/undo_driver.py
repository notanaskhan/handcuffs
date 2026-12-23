"""F063: the action-path guardrail's undo driver (split from action_path_drivers.py for its size limit).

The session gets a real ActSender whose journal holds one applied insert of " note" at the end of the
observation fixture's e7 value; `play_undo` drives the undo through its one production entry (`undo_last`)
and hands every client message (observes and the act) to the checker.
"""

from types import SimpleNamespace
from typing import Any

from hc.act.journal import UndoJournal
from hc.core.clock import FakeClock
from hc.session import undo_step
from hc.session.act_send import ActSender
from hc.session.run_once import TurnIO
from hc.wire.act import ActResultBody
from hc.wire.codec import ActResult
from hc.wire.outbox import ActOutbox
from unit.act.journal_support import make_act
from unit.session.run_support import FakeLink, observation


class UndoClient:
    """F063: the undo driver's client side of the ActSender: records each act, answers it verified."""

    def __init__(self) -> None:
        self.acts: list[Any] = []
        self.sender: ActSender | None = None

    async def send(self, message: Any) -> None:
        self.acts.append(message)
        assert self.sender is not None and self.sender.outbox.take(message)
        body = ActResultBody(action_id=message.body.action_id, status="verified", reason=None, ax_error=None,
                             readback=None, act_us=900, verify_us=100, range=None, via=None)  # fmt: skip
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


async def play_undo(r: Any) -> Any:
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
