"""Bring-forward wire pieces (F053, ADR 0037; protocol v1.5): the only place a `BringForward`, a
`BringBack` or the bring-forward overlay notice is built, the waits' constants, and the futures for
the client's answers.

- `message_from_ticket`: the ticket-bound body plus its ticket, validated strictly, the canonical body equal
  to the bytes safety bound (the act producer's rule for acts, F048). Called only by `Dispatcher._ready`.
- `bring_back_message`: ends the hold of one bring-forward at the turn's end. No ticket: the client restores
  only the home it recorded, only while its own hold record matches (ADR 0037 decision 5).
- `BringResults`: one future per (agent, action_id, kind) in flight; the Router delivers only answers that
  match a pending wait, everything else is counted and dropped. Separate from the act results, so an
  `act_result` can never end a bring-forward wait (or the reverse).
- `BRING_WAIT_MS` >= 800 (F052 Rev 7: the Stage Manager strip-to-stage arrival; 2000 since reach-any); the
  brain waits for `bring_forward_done` `BRING_RESULT_TIMEOUT_S` >= wait + 1.2 s (F052 delta review) and for
  `bring_back_done` `BRING_BACK_TIMEOUT_S` >= the client's 650 ms restore cap + 1.2 s.
"""

import asyncio
from typing import Final, Literal

from hc.core.canonical import canonical_bytes
from hc.safety.tickets import GateTicket, TicketError
from hc.wire.act import BringBackBody, BringForwardBody
from hc.wire.codec import BringBack, BringBackDone, BringForward, BringForwardDone, Overlay
from hc.wire.common import Point
from hc.wire.ui import OverlayBody

# reach-any (ADR 0070): the client caps the wait itself (300 ms on stage, 800 ms arriving on stage, 2000 ms
# for another Space, full screen, minimized, hidden or no window yet), so the brain allows the longest.
BRING_WAIT_MS: Final = 2000
BRING_RESULT_TIMEOUT_S: Final = 4.0  # the wait, the window steps (AX reads time-boxed) and the restore
BRING_BACK_TIMEOUT_S: Final = 2.0
OVERLAY_COLOUR: Final = "#4f7cff"  # the default agent colour (act may not import hc.agents, plan 2.1)
Kind = Literal["bring_forward", "bring_back"]
Answer = BringForwardDone | BringBackDone


def message_from_ticket(ticket: GateTicket, message_id: str, ts_ns: int) -> BringForward:
    """The only place a BringForward is built: the body safety bound plus its ticket, validated strictly."""
    if type(ticket) is not GateTicket or ticket.kind != "bring_forward":
        raise TicketError("not a bring_forward ticket")
    body = BringForwardBody.model_validate({**ticket.body(), "ticket": ticket.ticket}, strict=True)
    if canonical_bytes(body.model_dump(mode="json", exclude={"ticket"})) != ticket.body_bytes:
        raise TicketError("the wire body differs from the ticketed body")
    return BringForward(v=1, id=message_id, agent=ticket.agent, ts_ns=ts_ns, type="bring_forward", body=body)


def bring_back_message(agent: str, action_id: str, message_id: str, ts_ns: int) -> BringBack:
    return BringBack(v=1, id=message_id, agent=agent, ts_ns=ts_ns, type="bring_back",
                     body=BringBackBody(action_id=action_id))  # fmt: skip


def overlay_message(agent: str, notice: str | None, message_id: str, ts_ns: int,
                    cursor: Point | None = None) -> Overlay:  # fmt: skip
    """The agent's whole overlay state: the bring-forward notice (rendered by F070; `None` clears it) and,
    since F069, the character cursor (`None` hides it). Built only here; hc.act.overlay_state keeps the
    state."""
    body = OverlayBody(cursor=cursor, notice=notice, colour=OVERLAY_COLOUR, avatar=None)
    return Overlay(v=1, id=message_id, agent=agent, ts_ns=ts_ns, type="overlay", body=body)


class BringResults:
    """Futures for `bring_forward_done` and `bring_back_done`. `deliver` is synchronous and never raises."""

    def __init__(self) -> None:
        self._pending: dict[tuple[str, str, str], asyncio.Future[Answer | None]] = {}
        self.dropped = 0  # unknown, late or duplicate answers (counts only)
        self.foreign = 0  # an answer for a pending action id from another agent, or of the other kind

    def expect(self, agent: str, action_id: str, kind: Kind) -> asyncio.Future[Answer | None]:
        future: asyncio.Future[Answer | None] = asyncio.get_running_loop().create_future()
        self._pending[(agent, action_id, kind)] = future
        return future

    def forget(self, agent: str, action_id: str, kind: Kind) -> None:
        future = self._pending.pop((agent, action_id, kind), None)
        if future is not None and not future.done():
            future.cancel()

    def deliver(self, message: Answer) -> None:
        kind = "bring_forward" if isinstance(message, BringForwardDone) else "bring_back"
        key = (message.agent, message.body.action_id, kind)
        future = self._pending.get(key)
        if future is None:
            if any(k[1] == key[1] for k in self._pending):
                self.foreign += 1
            else:
                self.dropped += 1
            return
        if future.done():
            self.dropped += 1
            return
        future.set_result(message)

    def resolve_all(self) -> None:
        """A stop or a disconnect: every wait ends now (None: no answer, the stop outcome)."""
        for future in self._pending.values():
            if not future.done():
                future.set_result(None)
