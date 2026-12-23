"""F187 steps 8, 9, 10 and 12 (spec S-2, S-4, S-4a, S-5; ADR 0055 §§ 4, 5).

Stages can't add a card to a just-runs action; no default stage emits a heads-up; the decision model is
off by default and consulted only for one-tap actions; the risk rules loader keeps its one-tap tables and
ALWAYS_CONFIRM_RULES is pinned both ways.
"""

import asyncio
import dataclasses
import random
from pathlib import Path
from typing import Any

import pytest

from hc.core.action import Verb
from hc.decide.checks import DecisionChecks
from hc.decide.fake import FakeDecider, Raise
from hc.decide.verdict import DecisionAnswer
from hc.safety.gate import STAGE_TIMEOUT_S, Gate, GateDecision, Outcome
from hc.safety.risk import RulesError, parse_rules
from hc.safety.risk_model import RiskModelStage
from hc.safety.stages import ALWAYS_CONFIRM_RULES, default_stages
from unit.decide.check_support import checks
from unit.decide.support import Spans
from unit.safety.search_support import search
from unit.safety.smooth_support import (
    CHROME,
    MAIL,
    NOTES,
    PLAIN,
    TEXTEDIT,
    View,
    act,
    area,
    button,
    context,
    field,
)
from unit.safety.stage_support import stages_without_pre_undo

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


ROOT = Path(__file__).parents[3]
RISK_FILE = ROOT / "brain" / "hc" / "safety" / "rules" / "risk.toml"
SPEC = ROOT / "docs" / "spec.md"
CARDS = {"always_confirm.spend", "always_confirm.delete", "always_confirm.send", "always_confirm.quit",
         "always_confirm.grant"}  # fmt: skip
CALM = ["Details", "Archive", "Flag", "Move", "Mark as read", "Snooze", "Weiter", "Titel", "Open in tab",
        "Reload", "Next", "Back", "Filter", "Sort", "Löschen", "Zoom"]  # fmt: skip


def _random_just_runs(rng: random.Random) -> tuple[Any, Any, str | None]:
    bundle = rng.choice([MAIL, NOTES, TEXTEDIT, CHROME, PLAIN])
    ui = rng.choice(["en", "de", "fr", None])
    label = rng.choice([*CALM, None])
    kind = rng.randrange(4)
    if kind == 0:
        role = rng.choice(["AXButton", "AXCheckBox", "AXLink", "AXMenuItem"])
        return act(Verb.TAP, bundle=bundle), View(e1=button(label, role=role, in_web=rng.random() < 0.5)), ui
    if kind == 1:
        text = rng.choice(["hello", "lo-fi music", "a\nb" if bundle == TEXTEDIT else "abc"])
        target = area("Body") if bundle == TEXTEDIT else field(rng.choice(["Title", "Name", None]))
        return act(Verb.PUT, bundle=bundle, text=text), View(e1=target), ui
    if kind == 2:
        combo = rng.choice(["cmd+shift+n", "cmd+t", "tab", "down", "cmd+f", "escape"])
        return act(Verb.KEYS, None, bundle=bundle, combo=combo), View(button("Details")), ui
    focus = (
        search(value="lo-fi music") if bundle == CHROME else search()
    )  # F186 R2-1: a browser needs a value
    return act(Verb.KEYS, None, bundle=bundle, combo="return"), View(focus), ui


def test_property_stages_never_add_a_card_to_a_just_runs_action() -> None:
    rng = random.Random(187)
    stages = stages_without_pre_undo()
    gate = Gate(stages)
    for _ in range(400):
        a, view, ui = _random_just_runs(rng)
        d = asyncio.run(gate.decide(a, context(view, bundle=a.app.bundle_id, ui=ui)))
        assert d.outcome is Outcome.ALLOW, (a.verb, a.args, a.app.bundle_id, ui, d.rule_ids, d.reasons)


ALL_ROWS: list[tuple[Any, Any, str | None]] = [
    (act(Verb.TAP), View(e1=button(lbl)), ui)
    for lbl in ("Delete", "Send", "Pay", "Allow", "Archive", "OK", None, "Löschen", "‮X", "x" * 5000)
    for ui in ("en", "de")
] + [
    (act(Verb.KEYS, None, combo=c), View(f), "en")
    for c in ("return", "space", "f5", "cmd+q", "cmd+backspace", "j", "cmd+a")
    for f in (field("Message"), button("Details"), None, button(None, context="sheet"))
] + [
    (act(Verb.PUT, bundle=b, text=t), View(e1=tgt), "en")
    for b in (TEXTEDIT, PLAIN, "com.apple.Terminal")
    for t in ("x", "a\nb")
    for tgt in (area("Body"), field("To"), field("Password"), None)
]  # fmt: skip


def test_property_no_default_stage_ever_gives_a_heads_up() -> None:
    gate = Gate(stages_without_pre_undo())
    for a, view, ui in ALL_ROWS:
        d = asyncio.run(gate.decide(a, context(view, bundle=a.app.bundle_id, ui=ui)))
        assert d.outcome is not Outcome.CONFIRM_HEADS_UP, (a.verb, a.args, d.rule_ids)
        assert "risk.reversible_change" not in d.rule_ids


def _gate_with(decider: Any) -> tuple[Gate, DecisionChecks]:
    base = checks(None)
    chk = DecisionChecks(decider=decider, clock=base.clock, timing=Spans(), gate_limit_s=STAGE_TIMEOUT_S)
    return Gate(stages_without_pre_undo()), chk


def _decide(gate: Gate, chk: DecisionChecks | None, a: Any, view: Any, ui: str | None) -> GateDecision:
    c = dataclasses.replace(context(view, bundle=a.app.bundle_id, ui=ui), checks=chk)
    return asyncio.run(gate.decide(a, c))


def test_with_no_decisions_route_the_model_is_never_called() -> None:
    decider = FakeDecider([])
    gate = Gate(stages_without_pre_undo())
    for a, view, ui in ALL_ROWS:
        _decide(gate, None, a, view, ui)
    assert decider.calls == 0


def test_with_a_route_the_model_is_called_only_for_one_tap_rows() -> None:
    plain = Gate(stages_without_pre_undo())
    plain_runs = [_decide(plain, None, *r) for r in ALL_ROWS]
    cards = [d for d in plain_runs if d.outcome is Outcome.CONFIRM_MUST]
    returns = sum("keys:return-ambiguous" in d.reasons for d in cards)  # ADR 0072: + one return.v1 call each
    decider = FakeDecider([DecisionAnswer.NO_RISK] * 2 * len(ALL_ROWS))
    gate, chk = _gate_with(decider)
    for a, view, ui in ALL_ROWS:
        _decide(gate, chk, a, view, ui)
    assert 0 < decider.calls == len(cards) + returns


def test_model_deny_on_a_one_tap_row_denies() -> None:
    gate, chk = _gate_with(FakeDecider([DecisionAnswer.DENY]))
    d = _decide(gate, chk, act(Verb.TAP), View(e1=button("Delete")), "en")
    assert d.outcome is Outcome.DENY and "risk.model_deny" in d.rule_ids


@pytest.mark.parametrize("step", [DecisionAnswer.ASK, Raise(RuntimeError("down")), "malformed"])
def test_model_ask_timeout_or_malformed_leaves_the_tap(step: object) -> None:
    gate, chk = _gate_with(FakeDecider([step]))
    d = _decide(gate, chk, act(Verb.TAP), View(e1=button("Delete")), "en")
    assert d.outcome is Outcome.CONFIRM_MUST and "always_confirm.delete" in d.rule_ids


def test_model_is_not_called_for_just_runs_rows_even_with_a_route() -> None:
    decider = FakeDecider([DecisionAnswer.ASK] * 10)
    gate, chk = _gate_with(decider)
    d = _decide(gate, chk, act(Verb.TAP, bundle=MAIL), View(e1=button("Archive")), "en")
    assert d.outcome is Outcome.ALLOW and decider.calls == 0


def test_risk_model_stage_runs_last_and_only_after_a_card() -> None:
    stages = default_stages()
    assert isinstance(stages[-1], RiskModelStage)
    assert stages[-1].only_after_card is True


def test_risk_loader_refuses_dropping_a_one_tap_table() -> None:
    text = RISK_FILE.read_text(encoding="utf-8")
    for table in ("select_all_erase", "high_risk_app", "error"):
        start = text.index(f"[{table}]")
        end = text.find("\n\n", start)
        with pytest.raises(RulesError):
            parse_rules(text[:start] + text[end if end != -1 else len(text) :])


def test_risk_loader_refuses_dropping_a_terminal_or_ide() -> None:
    text = RISK_FILE.read_text(encoding="utf-8")
    for bundle in ("com.googlecode.iterm2", "com.microsoft.VSCode", "dev.zed.Zed", "com.apple.Terminal"):
        with pytest.raises(RulesError):
            parse_rules(text.replace(f'  "{bundle}",\n', ""))


def test_risk_loader_accepts_reversible_change_and_unsure_as_note_only() -> None:
    text = RISK_FILE.read_text(encoding="utf-8")
    for table in ("reversible_change", "unsure"):
        start = text.index(f"[{table}]")
        end = text.index("\n\n", start)
        parse_rules(text[:start] + text[end:])  # dropping a note-only table is accepted


def test_always_confirm_rules_are_pinned_both_ways() -> None:
    assert ALWAYS_CONFIRM_RULES == CARDS
    spec = SPEC.read_text(encoding="utf-8")
    s4 = spec[spec.index("- S-4 **One tap**") : spec.index("- S-4b")]
    for rule in CARDS:
        assert f"`{rule}`" in s4, rule
    for gone in ("always_confirm.credential", "always_confirm.uncertain", "always_confirm.newline"):
        assert gone not in ALWAYS_CONFIRM_RULES
