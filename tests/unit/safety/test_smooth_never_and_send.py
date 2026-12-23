"""F187 steps 6 and 7 (spec S-3, S-4 send; security review M3).

Never table: hard-deny rule ids, with no card and no override, the same in Rehearsal. One send rule: defined
once; a temp rules copy that marks send as just-runs turns the plain send rows into allow and leaves the rest,
and a Return with a money signal or a modal still taps.
"""

import dataclasses
import re
from pathlib import Path

import pytest

from hc.core.action import Verb
from hc.safety.confirm_rules import SEND_RULE, Asks, default_rules, parse_rules
from hc.safety.gate import GateDecision, Mode, Outcome
from hc.safety.stages import default_stages
from unit.safety.smooth_support import (
    PLAIN,
    View,
    act,
    app,
    area,
    button,
    context,
    decide,
    field,
    judge,
    keys,
    put,
    tap,
)

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


ROOT = Path(__file__).parents[3]
RULES_FILE = ROOT / "brain" / "hc" / "safety" / "rules" / "confirm.toml"


@pytest.mark.parametrize("mode", [Mode.LIVE, Mode.REHEARSAL])
@pytest.mark.parametrize("label", ["Password", "PIN", "One-time code", "Verification code", "Passcode"])
def test_credential_entry_is_deny_credential(label: str, mode: Mode) -> None:
    d = put(field(label), "hunter2", mode=mode)
    assert d.outcome is Outcome.DENY and d.rule_ids[0] == "deny.credential", (label, d.rule_ids)
    assert not any(r.startswith("always_confirm.") for r in d.rule_ids)


def test_typing_keys_into_a_credential_field_is_deny_credential() -> None:
    d = keys("a", field("Password"))
    assert d.outcome is Outcome.DENY and "deny.credential" in d.rule_ids


@pytest.mark.parametrize("mode", [Mode.LIVE, Mode.REHEARSAL])
def test_secure_field_is_deny_secure_field(mode: Mode) -> None:
    d = put(field("Anything", role="AXSecureTextField"), "x", mode=mode)
    assert d.outcome is Outcome.DENY and d.rule_ids[0] == "deny.secure_field"


@pytest.mark.parametrize("mode", [Mode.LIVE, Mode.REHEARSAL])
def test_never_rows_keep_their_rule_ids(mode: Mode) -> None:
    own = judge(act(Verb.TAP, bundle="dev.handcuffs.app"), View(e1=button("OK")), mode=mode)
    assert own.outcome is Outcome.DENY and own.rule_ids[0] == "deny.self"
    system = judge(act(Verb.TAP, bundle="com.apple.systempreferences"), View(e1=button("OK")), mode=mode)
    assert system.outcome is Outcome.DENY and system.rule_ids[0] == "deny.system_security"
    a = act(Verb.TAP, bundle="com.example.Other")
    outside = decide(a, context(View(e1=button("OK")), bundle=PLAIN, mode=mode))
    assert outside.outcome is Outcome.DENY and outside.rule_ids[0] == "deny.not_allowed"


def test_fence_text_is_never() -> None:
    tag = "0123abcd0123abcd"
    d = judge(act(Verb.PUT, text=f"x {tag} y"), View(e1=field("Title")), fence_tag=tag)
    assert d.outcome is Outcome.DENY and "deny.fence_text" in d.rule_ids


def test_any_handcuffs_process_by_pid_is_deny_self() -> None:
    a = act(Verb.TAP, bundle=PLAIN)
    assert a.app.pid == app().pid
    d = judge(a, View(e1=button("OK")), self_pids=frozenset({a.app.pid}))
    assert d.outcome is Outcome.DENY and d.rule_ids[0] == "deny.self"


def test_always_confirm_send_is_defined_once() -> None:
    """Exactly one definition site in hc.safety: the confirm rules (file and loader constant)."""
    sites = []
    for path in (ROOT / "brain" / "hc").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"[\"']always_confirm\.send[\"']", text):
            sites.append(path.relative_to(ROOT).as_posix())
    assert sites == ["brain/hc/safety/confirm_rules.py"] or sorted(sites) == sorted(
        ["brain/hc/safety/confirm_rules.py", "brain/hc/session/confirm_fields.py"]
    ), sites
    assert SEND_RULE == "always_confirm.send"
    assert 'id = "always_confirm.send"' in RULES_FILE.read_text(encoding="utf-8")


def test_the_shipped_rules_file_has_send_as_one_tap() -> None:
    assert default_rules().send_taps is True


def _flipped() -> list[object]:
    # A rules copy with the send flip and every ADR 0067 switch on. Since the policy table (2026-12-23) these
    # are its cells and send is pinned to ask there, so this copy can never ship; it tests the mechanics.
    rules = dataclasses.replace(parse_rules(RULES_FILE.read_text(encoding="utf-8")), send_taps=False,
                                asks=Asks(True, True, True, True, True))  # fmt: skip
    assert rules.send_taps is False
    return default_stages(confirm=rules)  # F063: no pre-undo stage left to drop


PLAIN_SENDS = {
    "return in a message field": lambda st: keys("return", field("Message"), stages=st),
    "tap send": lambda st: tap(button("Send"), stages=st),
    "tap send now": lambda st: tap(button("Send now"), stages=st),
    "tap submit": lambda st: tap(button("Submit"), stages=st),
    "tap share": lambda st: tap(button("Share"), stages=st),
    "line break in a chat box": lambda st: put(area("Message"), "a\nb", "com.apple.MobileSMS", stages=st),
}
OTHER_TAPS = {
    "delete": (lambda st: tap(button("Delete"), stages=st), "always_confirm.delete"),
    "buy": (lambda st: tap(button("Buy now"), stages=st), "always_confirm.spend"),
    "allow": (lambda st: tap(button("Allow"), stages=st), "always_confirm.grant"),
    "quit": (lambda st: keys("cmd+q", button("Details"), stages=st), "always_confirm.quit"),
    "pay": (lambda st: tap(button("Pay"), stages=st), "name_floor.pay"),
    "unreadable": (lambda st: tap(button("\u202edneS"), stages=st), "name_floor.unknown"),
}


@pytest.mark.parametrize("row", sorted(PLAIN_SENDS))
def test_flipping_send_turns_plain_sends_into_allow(row: str) -> None:
    assert PLAIN_SENDS[row](None).outcome is Outcome.CONFIRM_MUST
    d: GateDecision = PLAIN_SENDS[row](_flipped())
    assert d.outcome is Outcome.ALLOW, (row, d.rule_ids)
    assert "note:always_confirm.send" in d.reasons


@pytest.mark.parametrize("row", sorted(OTHER_TAPS))
def test_flipping_send_leaves_every_other_tap(row: str) -> None:
    run, rule = OTHER_TAPS[row]
    before, after = run(None), run(_flipped())
    assert before.outcome is after.outcome is Outcome.CONFIRM_MUST
    assert rule in before.rule_ids and rule in after.rule_ids


def test_flip_floor_return_with_money_in_the_focused_field_is_spend() -> None:
    d = keys("return", field("Amount", value="$49.99"), stages=_flipped())
    assert d.outcome is Outcome.CONFIRM_MUST and "always_confirm.spend" in d.rule_ids


def test_flip_floor_return_in_a_modal_is_grant() -> None:
    d = keys("return", field("Name", context="sheet"), stages=_flipped())
    assert d.outcome is Outcome.CONFIRM_MUST and "always_confirm.grant" in d.rule_ids
    v = keys("return", field("Name"), modal=True, stages=_flipped())
    assert v.outcome is Outcome.CONFIRM_MUST and "always_confirm.grant" in v.rule_ids


def test_flip_leaves_a_return_with_no_focus_never_allowed() -> None:
    """The red commit's flip row `keys return` with no focus: it is denied (hard-deny secure-unknown, stricter
    than the name_floor.unknown card) before and after the flip, never allow."""
    for stages in (None, _flipped()):
        d = keys("return", None, stages=stages)
        assert d.outcome is Outcome.DENY and d.rule_ids[0] == "deny.secure_field", d.rule_ids
        assert "name_floor.unknown" in d.rule_ids
