"""F053 (contract Rev 1 § 1.3, Rev 3 M20; ADR 0037): one gate decision mints one ticket kind.

A focus-change decision (`bring_forward` verb, verified pid) mints only a `bring_forward` ticket, always with
`hold: true` (the brain only ever asks the client to hold, R1); an act decision mints only an `act` ticket.
"""

import dataclasses

import pytest

from hc.safety import ledger
from hc.safety.tickets import TicketError, TicketKeys
from unit.safety.binding import BIND
from unit.safety.ticket_support import NOTES, act, decide, focus_act, reference_verify, wire_message


def session() -> tuple[TicketKeys, str]:
    keys = TicketKeys()
    return keys, keys.new_session()


def test_a_focus_decision_mints_bring_forward_with_hold() -> None:
    keys, key = session()
    f = focus_act()
    bf = keys.issuer().issue(decide(f), f, kind="bring_forward", wait_ms=800, binding=BIND)
    assert bf.body()["hold"] is True and bf.body()["wait_ms"] == 800
    assert bf.body()["app"] == {"bundle_id": "com.apple.Notes", "pid": 10}
    assert reference_verify(key, wire_message(bf))


def test_a_focus_decision_never_mints_an_act() -> None:
    keys, _ = session()
    f = focus_act()
    d = decide(f)
    with pytest.raises(TicketError):
        keys.issuer().issue(d, f, binding=BIND)
    assert keys.issuer().issue(d, f, kind="bring_forward", wait_ms=800, binding=BIND)  # not burnt


def test_an_act_decision_never_mints_bring_forward() -> None:
    keys, _ = session()
    a = act()
    d = decide(a)
    with pytest.raises(TicketError):
        keys.issuer().issue(d, a, kind="bring_forward", wait_ms=800, binding=BIND)
    assert keys.issuer().issue(d, a, binding=BIND).kind == "act"  # not burnt


def test_a_second_bring_forward_from_one_decision_is_refused() -> None:
    keys, _ = session()
    f = focus_act()
    d = decide(f)
    keys.issuer().issue(d, f, kind="bring_forward", wait_ms=800, binding=BIND)
    with pytest.raises(TicketError):
        keys.issuer().issue(d, f, kind="bring_forward", wait_ms=800, binding=BIND)


def test_no_pid_no_focus_record() -> None:
    keys, _ = session()
    f = focus_act(dataclasses.replace(NOTES, pid=None))
    d = decide(f)
    entry = ledger.peek(d.decision_id)
    assert entry is not None and entry.focus is False
    with pytest.raises(TicketError):
        keys.issuer().issue(d, f, kind="bring_forward", wait_ms=800, binding=BIND)


def test_the_record_is_marked_focus_only_for_the_focus_verb() -> None:
    session()
    f, a = focus_act(), act()
    df, da = decide(f), decide(a)
    focus_entry, act_entry = ledger.peek(df.decision_id), ledger.peek(da.decision_id)
    assert focus_entry is not None and focus_entry.focus is True and focus_entry.act_body is None
    assert act_entry is not None and act_entry.focus is False
