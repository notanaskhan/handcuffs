"""F037: gate tickets minted by hc.safety.tickets (docs/sprints/F037.md rev 2, ADR 0009)."""

import copy
import dataclasses
import hashlib
import hmac
import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from hc.core.action import Verb
from hc.safety.gate import GateDecision, Mode, Outcome
from hc.safety.tickets import TICKET_TTL_NS, GateTicket, TicketError, TicketKeys
from unit.safety.binding import BIND
from unit.safety.ticket_support import (
    AGENT,
    FP,
    NOTES,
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


def test_allowed_live_action_gets_a_ticket_the_reference_verifier_accepts() -> None:
    keys, key = session()
    a = act()
    d = decide(a)
    ticket = keys.issuer().issue(d, a, binding=BIND)
    assert type(ticket) is GateTicket and ticket.kind == "act" and ticket.agent == "agt_1"
    body = ticket.body()
    assert body == {
        "action_id": a.id, "decision_id": d.decision_id, "live": True,
        "app": {"bundle_id": "com.apple.Notes", "pid": 10}, "gen": 7,
        "target": {"ref": "e1", "fingerprint": FP}, "args": {"op": "press"},
        "arm_id": BIND.arm_id, "expires_ns": BIND.now_ns + TICKET_TTL_NS, "focus_fp": None, "task_seq": 1,
    }  # fmt: skip
    assert reference_verify(key, wire_message(ticket))


@pytest.mark.parametrize(
    ("line", "args", "target"),
    [
        (Verb.PUT, {"text": "Hi", "at": "end"}, "e3"),
        (Verb.PUT, {"text": "Hi", "at": "replace"}, "e3"),
        (Verb.KEYS, {"combo": "cmd+a"}, None),
        (Verb.SCROLL, {"direction": "down", "amount": 3}, None),
        (Verb.PICK, {"item": "Red"}, "e3"),
    ],
)
def test_body_is_derived_from_the_evaluated_action(
    line: Verb, args: dict[str, Any], target: str | None
) -> None:
    keys, key = session()
    a = act(line, target, **args)
    ticket = keys.issuer().issue(decide(a), a, binding=BIND)
    op = ticket.body()["args"]
    expected = {Verb.PUT: "set" if args.get("at") == "replace" else "insert", Verb.KEYS: "keys",
                Verb.SCROLL: "scroll", Verb.PICK: "pick"}[line]  # fmt: skip
    assert op["op"] == expected
    assert reference_verify(key, wire_message(ticket))


TAMPER = {
    "op": lambda m: m["body"]["args"].update(op="keys", combo="cmd+q"),
    "args": lambda m: m["body"].update(args={"op": "insert", "text": "x", "at": "end"}),
    "fingerprint": lambda m: m["body"]["target"].update(fingerprint="fp_ffffffffffffffff"),
    "ref": lambda m: m["body"]["target"].update(ref="e2"),
    "app": lambda m: m["body"]["app"].update(bundle_id="com.apple.Safari"),
    "pid": lambda m: m["body"]["app"].update(pid=11),
    "agent": lambda m: m.update(agent="agt_2"),
    "live": lambda m: m["body"].update(live=False),
    "action_id": lambda m: m["body"].update(action_id="act_other"),
    "decision_id": lambda m: m["body"].update(decision_id="dec_other"),
    "gen": lambda m: m["body"].update(gen=8),
    "type": lambda m: m.update(type="bring_forward"),
    "ticket": lambda m: m["body"].update(ticket="0" * 64),
}


@pytest.mark.parametrize("field", sorted(TAMPER))
def test_any_field_tampered_after_ticketing_is_refused(field: str) -> None:
    keys, key = session()
    a = act()
    message = wire_message(keys.issuer().issue(decide(a), a, binding=BIND))
    assert reference_verify(key, message)
    forged = copy.deepcopy(message)
    TAMPER[field](forged)
    assert not reference_verify(key, forged)


def test_previous_session_key_is_refused_and_disconnect_drops_the_key() -> None:
    keys, k1 = session()
    a = act()
    old = wire_message(keys.issuer().issue(decide(a), a, binding=BIND))
    k2 = keys.new_session()
    assert k1 != k2 and len(bytes.fromhex(k2)) == 32
    assert reference_verify(k1, old) and not reference_verify(k2, old)
    keys.on_session(dataclasses.make_dataclass("E", ["kind"])("disconnected"))
    b = act()
    with pytest.raises(TicketError):
        keys.issuer().issue(decide(b), b, binding=BIND)
    keys.new_session()
    c = act()
    assert keys.issuer().issue(decide(c), c, binding=BIND)


def test_authenticated_event_does_not_drop_the_key() -> None:
    keys, _ = session()
    keys.on_session(dataclasses.make_dataclass("E", ["kind"])("authenticated"))
    a = act()
    assert keys.issuer().issue(decide(a), a, binding=BIND)


def test_no_session_yet_raises() -> None:
    a = act()
    with pytest.raises(TicketError):
        TicketKeys().issuer().issue(decide(a), a, binding=BIND)


@pytest.mark.parametrize("outcome", [Outcome.CONFIRM_MUST, Outcome.CONFIRM_HEADS_UP, Outcome.DENY])
def test_non_allow_decision_without_confirmation_raises(outcome: Outcome) -> None:
    keys, _ = session()
    a = act()
    with pytest.raises(TicketError):
        keys.issuer().issue(decide(a, outcome), a, binding=BIND)


def test_rehearsal_decision_raises() -> None:
    keys, _ = session()
    a = act()
    with pytest.raises(TicketError):
        keys.issuer().issue(decide(a, ctx=live_ctx(mode=Mode.REHEARSAL)), a, binding=BIND)


def test_forged_or_altered_decisions_raise() -> None:
    keys, _ = session()
    a = act()
    real = decide(a, Outcome.CONFIRM_MUST)
    promoted = dataclasses.replace(real, outcome=Outcome.ALLOW)  # same id, outcome lifted to allow
    with pytest.raises(TicketError):
        keys.issuer().issue(promoted, a, binding=BIND)
    invented = dataclasses.replace(decide(act()), decision_id="dec_invented")
    with pytest.raises(TicketError):
        keys.issuer().issue(invented, a, binding=BIND)
    with pytest.raises(TicketError):
        keys.issuer().issue(object(), a, binding=BIND)  # type: ignore[arg-type]


def test_each_decision_is_consumed_once() -> None:
    keys, _ = session()
    a = act()
    d = decide(a)
    keys.issuer().issue(d, a, binding=BIND)
    with pytest.raises(TicketError):
        keys.issuer().issue(d, a, binding=BIND)


def test_an_action_that_differs_from_the_one_decided_raises() -> None:
    keys, _ = session()
    a = act(Verb.PUT, "e3", text="hello", at="end")
    d = decide(a)
    swapped = dataclasses.replace(a, args={"text": "rm -rf ~", "at": "end"})
    with pytest.raises(TicketError):
        keys.issuer().issue(d, swapped, binding=BIND)


def test_table_seen_at_decide_time_is_what_gets_bound() -> None:
    keys, _ = session()
    table = Table()
    a = act()
    d = decide(a, ctx=live_ctx(resolver=table))
    table.fps["e1"], table.gen = "fp_9999999999999999", 99  # the table moves on after the decision
    body = keys.issuer().issue(d, a, binding=BIND).body()
    assert body["target"]["fingerprint"] == FP and body["gen"] == 7


def test_unresolvable_target_or_non_input_verb_gets_no_ticket() -> None:
    keys, _ = session()
    for a in (act(target="e5"), act(Verb.SAY, None, text="hi"), act(Verb.WAIT, None, ms=10)):
        with pytest.raises(TicketError):
            keys.issuer().issue(decide(a), a, binding=BIND)


def test_lone_surrogate_in_args_raises() -> None:
    keys, _ = session()
    a = act(Verb.PUT, "e3", text="bad \ud800 text", at="end")
    with pytest.raises(TicketError):
        keys.issuer().issue(decide(a), a, binding=BIND)


def test_launch_binds_the_gate_checked_bundle_id() -> None:
    keys, key = session()
    a = act(Verb.LAUNCH, None, app="Notes")
    ticket = keys.issuer().issue(decide(a), a, binding=BIND)
    body = ticket.body()
    assert body["args"] == {"op": "launch", "bundle_id": "com.apple.Notes"}  # F192 D10: exact (was folded)
    assert body["target"] is None and reference_verify(key, wire_message(ticket))


def test_bring_forward_ticket_is_separate_from_the_act_ticket() -> None:
    """F053 (ADR 0037): a focus decision mints the bring_forward ticket; the act has its own decision."""
    keys, key = session()
    f = focus_act()
    d = decide(f)
    bf = keys.issuer().issue(d, f, kind="bring_forward", wait_ms=500, binding=BIND)
    assert bf.kind == "bring_forward"
    assert bf.body() == {"action_id": f.id, "decision_id": d.decision_id,
                         "app": {"bundle_id": "com.apple.Notes", "pid": 10}, "wait_ms": 500, "hold": True,
                         "arm_id": BIND.arm_id, "expires_ns": BIND.now_ns + TICKET_TTL_NS,
                         "task_seq": 1}  # fmt: skip
    assert reference_verify(key, wire_message(bf))
    a = act()
    act_ticket = keys.issuer().issue(decide(a), a, binding=BIND)
    assert act_ticket.ticket != bf.ticket
    for bad in (0, 2001, None):
        b = focus_act()
        with pytest.raises(TicketError):
            keys.issuer().issue(decide(b), b, kind="bring_forward", wait_ms=bad, binding=BIND)  # type: ignore[arg-type]
    for good in (1, 2000):  # positive control: the refusals above are about wait_ms, not the decision
        g = focus_act()
        assert keys.issuer().issue(decide(g), g, kind="bring_forward", wait_ms=good, binding=BIND)


def test_gate_ticket_cannot_be_built_outside_safety() -> None:
    with pytest.raises(TypeError):
        GateTicket("act", "agt_1", b"{}", "0" * 64)  # type: ignore[call-arg]


def test_key_and_ticket_never_appear_in_repr_str_logs_or_errors(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    keys, key = session()
    a = act()
    d: GateDecision = decide(a)
    issuer = keys.issuer()
    ticket = issuer.issue(d, a, binding=BIND)
    shown = " ".join(f"{x!r} {x!s}" for x in (keys, issuer, ticket))
    errors = []
    for bad in (d, object()):
        try:
            issuer.issue(bad, a, binding=BIND)  # type: ignore[arg-type]
        except TicketError as err:
            errors.append(f"{err!r} {err} {err.__cause__!r}")
    keys.on_session(dataclasses.make_dataclass("E", ["kind"])("disconnected"))
    try:
        issuer.issue(decide(act()), act(), binding=BIND)
    except TicketError as err:
        errors.append(repr(err))
    everything = shown + " ".join(errors) + caplog.text
    assert key not in everything and ticket.ticket not in everything
    assert key.upper() not in everything
    assert not hasattr(keys, "__dict__") and not hasattr(ticket, "__dict__")


def test_key_bytes_are_32_raw_bytes_from_the_injected_source() -> None:
    calls: list[int] = []

    def fake(n: int) -> bytes:
        calls.append(n)
        return bytes(range(n))

    keys = TicketKeys(random_bytes=fake)
    assert keys.new_session() == bytes(range(32)).hex() and calls == [32]


def test_ticket_is_lowercase_hex64() -> None:
    keys, _ = session()
    a = act()
    t = keys.issuer().issue(decide(a), a, binding=BIND).ticket
    assert len(t) == 64 and t == t.lower() and int(t, 16) >= 0
    assert NOTES.bundle_id and AGENT.id


# --- secret scan (until F087's tests/guardrails/secret_scan.py lands) ----------------------------------

ROOT = Path(__file__).parents[3]
HEX64 = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{64}(?![0-9a-fA-F])")
GOLDEN = ROOT / "protocol/fixtures/tickets/golden.json"
SKIP_SUFFIXES = (".lock", ".resolved", ".png", ".pdf")
PUBLIC = {
    "95bd0aad6dced5ebc63436f459c06ab21a8d107cd842fb57f5c3a1e91bca8611",  # Unicode confusables.txt hash
    "6ed3ee967c9dfdf6677d563c9985182fbc50a2efb7d6059cd57b2e2ce18f5b92",  # F192: confusables 18.0.0
    "31560ea435133f1f81691492e56a84471e618ce242a835eb87e24c79c57c993c",  # F159: python-build-standalone archive
}


def _obviously_fake(value: str) -> bool:
    """A repeating pattern (period <= 16 hex digits), e.g. 0123456789abcdef x4 or aaaa...a."""
    return any(value == (value[:p] * (64 // p + 1))[:64] for p in range(1, 17))


def _golden_allowed() -> set[str]:
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    key = bytes.fromhex(golden["key"])
    assert key == b"NOT-A-REAL-KEY-handcuffs-golden!"
    macs = {c["mac"] for c in golden["canonical"]}
    macs |= {m["message"]["body"]["ticket"] for m in golden["messages"]}
    for case in golden["canonical"]:  # every MAC here is derived from the fake key, so none is a secret
        assert hmac.new(key, bytes.fromhex(case["canonical_hex"]), hashlib.sha256).hexdigest() == case["mac"]
    return macs | {golden["key"]}


def test_no_real_looking_key_or_ticket_is_committed() -> None:
    tracked = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    allowed = PUBLIC | _golden_allowed()
    found = []
    for rel in filter(None, tracked.decode().split("\0")):
        path = ROOT / rel
        if rel.endswith(SKIP_SUFFIXES) or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        found += [
            f"{rel}: {v[:8]}..." for v in HEX64.findall(text) if v not in allowed and not _obviously_fake(v)
        ]
    assert found == []
