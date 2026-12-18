"""F049 (ADR 0033, contract § 1.1, Rev 2 V11): every ticket binds the Live period and a 2 s expiry.

Offline: a fake resolver, the real gate, the real issuer, and a Python reference verifier.
"""

from typing import Any

import pytest

from hc.core.action import Verb
from hc.safety.gate import Outcome
from hc.safety.intent import TargetInfo
from hc.safety.tickets import TICKET_TTL_NS, LiveBinding, TicketError, TicketKeys
from unit.safety.binding import ARM_ID, BIND
from unit.safety.ticket_support import (
    FP2,
    Table,
    act,
    decide,
    focus_act,
    live_ctx,
    reference_verify,
    wire_message,
)


def session() -> tuple[TicketKeys, str]:
    keys = TicketKeys()
    return keys, keys.new_session()


def test_the_body_carries_the_arm_id_and_the_expiry_under_the_mac() -> None:
    keys, key = session()
    a = act()
    ticket = keys.issuer().issue(decide(a), a, binding=LiveBinding(ARM_ID, 5_000))
    body = ticket.body()
    assert body["arm_id"] == ARM_ID and body["expires_ns"] == 5_000 + TICKET_TTL_NS == 2_000_005_000
    wire = wire_message(ticket)
    assert reference_verify(key, wire)
    for field, value in (("arm_id", "msg_otherarm0001"), ("expires_ns", body["expires_ns"] + 1)):
        changed = {**wire, "body": {**wire["body"], field: value}}
        assert not reference_verify(key, changed)  # both are covered by the MAC


@pytest.mark.parametrize(
    "binding",
    [
        None,
        object(),
        LiveBinding("", 0),
        LiveBinding("arm_x", 0),
        LiveBinding("msg_short", 0),
        LiveBinding(ARM_ID, -1),
        LiveBinding(ARM_ID, 2**63),
        LiveBinding(ARM_ID, 1.5),  # type: ignore[arg-type]
    ],
)
def test_a_ticket_without_a_valid_binding_is_refused(binding: Any) -> None:
    keys, _ = session()
    a = act()
    with pytest.raises(TicketError):
        keys.issuer().issue(decide(a), a, binding=binding)


def test_a_bad_binding_does_not_burn_the_decision() -> None:
    """Rev 2 V11: the binding is validated before the ledger record is consumed."""
    keys, _ = session()
    a = act()
    d = decide(a)
    with pytest.raises(TicketError):
        keys.issuer().issue(d, a, binding=LiveBinding("arm_x", 0))
    assert keys.issuer().issue(d, a, binding=BIND).body()["arm_id"] == ARM_ID


def test_a_bring_forward_ticket_needs_a_focus_decision() -> None:
    """F053 (ADR 0037): bring-forward only for a focus-change decision; an act decision or `look` can't mint
    one (the gate never judged them as a focus change)."""
    keys, _ = session()
    for a in (act(Verb.LOOK, None), act()):
        d = decide(a)
        with pytest.raises(TicketError):
            keys.issuer().issue(d, a, kind="bring_forward", wait_ms=300, binding=BIND)


def test_a_bring_forward_ticket_binds_the_same_fields() -> None:
    keys, key = session()
    f = focus_act()
    bf = keys.issuer().issue(decide(f), f, kind="bring_forward", wait_ms=300, binding=BIND)
    assert bf.body()["arm_id"] == ARM_ID and bf.body()["expires_ns"] == TICKET_TTL_NS
    assert reference_verify(key, wire_message(bf))


class Focused(Table):
    def __init__(self, focused: TargetInfo | None, fingerprint: object) -> None:
        super().__init__()
        self._focused, self._fp = focused, fingerprint

    def focused(self) -> TargetInfo | None:
        return self._focused

    def focused_fingerprint(self) -> object:
        return self._fp


FIELD = TargetInfo("AXTextField", "Title")


@pytest.mark.parametrize(
    ("verb", "target", "args", "resolver", "want"),
    [
        (Verb.KEYS, None, {"combo": "cmd+a"}, Focused(FIELD, FP2), FP2),
        (Verb.PUT, "e3", {"text": "x", "at": "selection"}, Focused(FIELD, FP2), FP2),
        (Verb.KEYS, None, {"combo": "cmd+a"}, Focused(None, FP2), None),  # stale or no single focus
        (Verb.KEYS, None, {"combo": "cmd+a"}, Focused(FIELD, "fp_bad"), None),
        (Verb.KEYS, None, {"combo": "cmd+a"}, Focused(FIELD, None), None),
        (Verb.TAP, "e1", {}, Focused(FIELD, FP2), None),  # only keys and put carry it
    ],
)
def test_focus_fp_is_the_judged_focus_for_keys_and_put_only(
    verb: Verb, target: str | None, args: dict[str, Any], resolver: Table, want: str | None
) -> None:
    keys, _ = session()
    a = act(verb, target, **args)
    d = decide(a, Outcome.ALLOW, live_ctx(resolver=resolver))
    assert keys.issuer().issue(d, a, binding=BIND).body()["focus_fp"] == want
