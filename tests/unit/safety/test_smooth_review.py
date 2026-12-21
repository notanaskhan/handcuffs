"""F187 security review fixes (MEDIUM 1, MEDIUM 2, the M3 line-break floor).

MEDIUM 1: in a non-English UI, typed text is redacted whatever else the gate found (a line break's send
card must not drop the non-English field note). MEDIUM 2: in any modal or consent context, an unnamed
non-editable control is a grant, for taps and picks. M3: under the send flip a line break typed into a field
that shows money still taps (spend).
"""

import asyncio
import dataclasses
from pathlib import Path

import pytest

from hc.act.dispatcher import Dispatcher
from hc.core.action import Verb
from hc.safety.confirm_rules import parse_rules
from hc.safety.gate import Gate, Mode, Outcome
from hc.safety.pre_undo import PreUndoTypingStage
from hc.safety.stages import default_stages
from unit.safety.smooth_support import View, act, all_on, area, button, context, field, judge, put, tap
from unit.safety.stage_support import stages_without_pre_undo

SECRET = "hunter2canary"
RULES_FILE = Path(__file__).parents[3] / "brain" / "hc" / "safety" / "rules" / "confirm.toml"
GRANT = "always_confirm.grant"
NOTE = "note:always_confirm.non_english_field"


def _lines(mode: Mode, sends: bool) -> list[str]:
    lines: list[str] = []
    a = dataclasses.replace(act(Verb.PUT, text=f"{SECRET}\n", at="end"), line_no=1)  # a keyed plan line
    c = context(View(e1=field("Mot de passe")), ui="fr", mode=mode, labels=all_on(sends=sends))
    gate = Gate(stages_without_pre_undo())
    asyncio.run(Dispatcher(gate, emit=lines.append, stopped=lambda: False).dispatch(a, c))
    return lines


@pytest.mark.parametrize("mode", [Mode.LIVE, Mode.REHEARSAL])
@pytest.mark.parametrize("sends", [True, False])
def test_non_english_field_with_a_line_break_is_redacted(mode: Mode, sends: bool) -> None:
    lines = _lines(mode, sends)
    assert lines and SECRET not in "".join(lines), lines
    assert "<redacted" in lines[0] and "gate.bad_input" not in lines[0], lines[0]


def test_non_english_field_note_is_kept_beside_a_card() -> None:
    d = put(field("Mot de passe"), "x\n", ui="fr")
    assert d.outcome is Outcome.CONFIRM_MUST and "always_confirm.send" in d.rule_ids
    assert NOTE in d.reasons


@pytest.mark.parametrize("role", ["AXImage", "AXGroup", "AXCheckBox", "AXRadioButton", "AXCell",
                                  "AXStaticText", "AXButton", "AXMenuItem", "AXPopUpButton"])  # fmt: skip
@pytest.mark.parametrize("ctx", ["sheet", "dialog", "popover", "consent"])
def test_unnamed_control_in_a_modal_or_consent_context_is_a_grant(role: str, ctx: str) -> None:
    d = tap(button(None, role=role, context=ctx))
    assert d.outcome is Outcome.CONFIRM_MUST and GRANT in d.rule_ids, (role, ctx, d.rule_ids)
    assert "grant:unnamed" in d.reasons


@pytest.mark.parametrize("role", ["AXImage", "AXGroup", "AXCheckBox", "AXButton"])
def test_unnamed_control_outside_a_modal_just_runs(role: str) -> None:
    d = tap(button(None, role=role))
    assert d.outcome is Outcome.ALLOW, (role, d.rule_ids)


def test_pick_on_an_unnamed_button_in_a_sheet_is_a_grant() -> None:
    d = judge(act(Verb.PICK, item="•"), View(e1=button(None, role="AXPopUpButton", context="sheet")))
    assert d.outcome is Outcome.CONFIRM_MUST and GRANT in d.rule_ids, d.rule_ids


def _flipped() -> list[object]:
    rules = parse_rules(RULES_FILE.read_text(encoding="utf-8").replace("tap = true", "tap = false", 1))
    return [s for s in default_stages(confirm=rules) if not isinstance(s, PreUndoTypingStage)]


def test_flip_floor_line_break_into_a_field_with_money_is_spend() -> None:
    target = area("Amount", value="$49.99")
    d = put(target, "a\nb", "com.apple.MobileSMS", stages=_flipped())
    assert d.outcome is Outcome.CONFIRM_MUST and "always_confirm.spend" in d.rule_ids, d.rule_ids


def test_flip_line_break_into_a_plain_chat_box_just_runs() -> None:
    d = put(area("Message"), "a\nb", "com.apple.MobileSMS", stages=_flipped())
    assert d.outcome is Outcome.ALLOW, d.rule_ids


@pytest.mark.parametrize("label", ["Zezwól", "Tillåt", "允许"])
@pytest.mark.parametrize("ctx", ["sheet", "consent"])
@pytest.mark.parametrize("ui", ["en", "de", None])
def test_unreadable_label_in_a_modal_or_consent_page_is_a_grant(label: str, ctx: str, ui: str | None) -> None:
    """Evaluator MEDIUM (spec S-4): a label the English list can't read is a grant on consent pages too, and a
    non-Latin script (no Latin tokens at all) counts as unreadable."""
    d = tap(button(label, context=ctx), ui=ui)
    assert d.outcome is Outcome.CONFIRM_MUST and GRANT in d.rule_ids, (label, ctx, ui, d.rule_ids)
    assert "grant:unreadable" in d.reasons


def test_unreadable_label_outside_a_modal_just_runs() -> None:
    assert tap(button("允许"), ui=None).outcome is Outcome.ALLOW


def test_oversized_typed_text_is_one_tap() -> None:
    d = put(field("Title"), "a" * 20000)
    assert d.outcome is Outcome.CONFIRM_MUST and "name_floor.oversized" in d.rule_ids, d.rule_ids


def test_flip_floor_return_with_an_unknown_focus_counts_as_money() -> None:
    """The M3 floor's fail-closed branch: the focus can't be read, so the flip must not lower the Return."""
    from hc.safety.stages import AlwaysConfirmStage

    flipped = parse_rules(RULES_FILE.read_text(encoding="utf-8").replace("tap = true", "tap = false", 1))
    a = act(Verb.KEYS, None, combo="return")
    result = AlwaysConfirmStage(flipped)(a, context(View(error=True)))
    assert result.outcome is Outcome.CONFIRM_MUST and "always_confirm.spend" in result.rule_ids, result
