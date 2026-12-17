"""F037: in Live (armed), the dispatcher builds `act` only from a GateTicket (docs/sprints/F037.md rev 2)."""

import asyncio
import json
from typing import Any

from hc.act.dispatcher import Dispatched, Dispatcher
from hc.core.action import Verb
from hc.core.canonical import canonical_bytes
from hc.safety.gate import Gate, Mode, Outcome
from hc.safety.tickets import TicketKeys
from hc.wire.codec import Act, dump, parse
from unit.safety.binding import ARM_ID
from unit.safety.ticket_support import Fixed, act, live_ctx, reference_verify


def harness(
    outcome: Outcome = Outcome.ALLOW, *, armed: bool = True
) -> tuple[Dispatcher, TicketKeys, str, list[str]]:
    keys = TicketKeys()
    key = keys.new_session()
    lines: list[str] = []
    d = Dispatcher(
        Gate([Fixed(outcome)]),
        emit=lines.append,
        stopped=lambda: False,
        tickets=keys.issuer(),
        armed=lambda: armed,
        arm_id=lambda: ARM_ID,
    )
    return d, keys, key, lines


def run(d: Dispatcher, *args: Any) -> Dispatched:
    result = asyncio.run(d.dispatch(*args))
    assert result.sent is False
    return result


def test_allowed_live_action_carries_a_ticket_that_verifies_on_the_wire_line() -> None:
    d, _, key, lines = harness()
    a = act(Verb.PUT, "e3", text='Café "q"\nnext', at="end")
    result = run(d, a, live_ctx())
    assert result.event == "ready" and type(result.act) is Act and result.ticket is not None
    line = dump(result.act)  # the wire line the client will receive
    decoded = parse(line)
    assert type(decoded) is Act
    wire = json.loads(dump(decoded))
    assert reference_verify(key, wire)
    # Safety's bound body and the dumped ActBody are byte-identical.
    body = {k: v for k, v in wire["body"].items() if k != "ticket"}
    assert canonical_bytes(body) == result.ticket.body_bytes
    assert wire["body"]["ticket"] == result.ticket.ticket
    assert wire["agent"] == "agt_1" and wire["body"]["live"] is True
    assert result.ticket.ticket not in "".join(lines) and key not in "".join(lines)
    assert lines == []  # F049: nothing is printed until act_send wrote it
    assert result.acting is not None and result.acting[0].startswith("acting: [Ada · Notes] put e3")
    assert json.loads(result.acting[1])["event"] == "acting"
    assert wire["body"]["arm_id"] == ARM_ID and wire["body"]["expires_ns"] > 0


def test_not_armed_live_is_still_held() -> None:
    d, *_ = harness(armed=False)
    result = run(d, act(), live_ctx())
    assert result.event == "held" and result.act is None


def test_no_issuer_live_is_held() -> None:
    lines: list[str] = []
    d = Dispatcher(Gate([Fixed(Outcome.ALLOW)]), emit=lines.append, stopped=lambda: False, armed=lambda: True)
    assert run(d, act(), live_ctx()).event == "held"


def test_confirm_outcomes_are_held_without_a_confirmation() -> None:
    for outcome in (Outcome.CONFIRM_MUST, Outcome.CONFIRM_HEADS_UP):
        d, *_ = harness(outcome)
        result = run(d, act(), live_ctx())
        assert result.event == "held" and result.act is None


def test_rehearsal_never_builds_an_act() -> None:
    d, *_ = harness()
    result = run(d, act(), live_ctx(mode=Mode.REHEARSAL))
    assert result.event == "planned" and result.act is None


def test_ticket_failure_fails_closed() -> None:
    d, keys, _, lines = harness()
    keys.on_session(type("E", (), {"kind": "disconnected"})())
    result = run(d, act(), live_ctx())
    assert result.event == "denied" and result.act is None
    assert lines[0].startswith("denied: gate.ticket")


def test_non_input_verb_in_live_builds_no_act() -> None:
    d, *_ = harness()
    result = run(d, act(Verb.SAY, None, text="hi"), live_ctx())
    assert result.event == "held" and result.act is None


def test_unresolvable_target_in_live_is_denied() -> None:
    d, _, _, lines = harness()
    assert run(d, act(target="e5"), live_ctx()).event == "denied"
    assert lines[0].startswith("denied: gate.ticket")


def test_wire_validation_failure_fails_closed() -> None:
    d, *_ = harness()
    too_long = "x" * 2001  # safety binds it; the wire model refuses it
    result = run(d, act(Verb.PUT, "e3", text=too_long, at="end"), live_ctx())
    assert result.event == "denied" and result.act is None
