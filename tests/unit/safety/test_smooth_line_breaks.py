"""F187 step 5 (L24, security review H4; spec S-4a): where a typed line break just runs.

Only into an AXTextArea (no modal) of a pinned editor app, or a web text area in a browser whose developer
tools facts are probe-pinned, outside them. Anything else is judged like `keys return`: always_confirm.send.
"""

from pathlib import Path

import pytest

from hc.safety.confirm_rules import ConfirmRules, RulesError, default_rules, load_rules, parse_rules
from hc.safety.gate import Outcome
from hc.safety.stages import default_stages
from unit.safety.smooth_support import CHROME, TERMINAL, area, field, put

SEND = "always_confirm.send"
EDITORS = ("com.apple.TextEdit", "com.apple.Notes", "com.apple.iWork.Pages", "com.apple.mail")
RULES_FILE = Path(__file__).parents[3] / "brain" / "hc" / "safety" / "rules" / "confirm.toml"
PIN = """
[[line_breaks.devtools]]
bundle_id = "com.google.Chrome"
role = "AXTextArea"
label = "Console prompt"
"""


def with_pin() -> ConfirmRules:
    return parse_rules(RULES_FILE.read_text(encoding="utf-8") + PIN)


def pinned_stages() -> list[object]:

    return default_stages(confirm=with_pin())  # F063: no pre-undo stage left to drop


@pytest.mark.parametrize("bundle", EDITORS)
def test_line_break_in_an_editor_text_area_just_runs(bundle: str) -> None:
    d = put(area("Body"), "a\nb", bundle)
    assert d.outcome is Outcome.ALLOW, (bundle, d.rule_ids)
    assert "note:always_confirm.newline" in d.reasons


def test_web_text_area_in_a_browser_with_pinned_devtools_facts_just_runs() -> None:
    d = put(area("Comment", in_web=True), "a\nb", CHROME, ui=None, stages=pinned_stages())
    assert d.outcome is Outcome.ALLOW, d.rule_ids


def test_web_text_area_matching_the_devtools_pin_is_a_send() -> None:
    target = area("Console prompt", in_web=True)
    d = put(target, "a\nb", CHROME, ui=None, stages=pinned_stages())
    assert d.outcome is Outcome.CONFIRM_MUST and SEND in d.rule_ids


def test_web_text_area_in_a_browser_with_no_pinned_devtools_facts_is_a_send() -> None:
    """Fail closed (contract D5): the shipped rules hold no developer-tools facts yet."""
    assert default_rules().devtools == ()
    d = put(area("Comment", in_web=True), "a\nb", CHROME, ui=None)
    assert d.outcome is Outcome.CONFIRM_MUST and SEND in d.rule_ids


@pytest.mark.parametrize(
    "row,target,bundle",
    [
        ("single-line field", field("To"), "com.apple.TextEdit"),
        ("text area in a sheet", area("Body", context="sheet"), "com.apple.TextEdit"),
        ("messages", area("Message"), "com.apple.MobileSMS"),
        ("slack", area("Message", in_web=True), "com.tinyspeck.slackmacgap"),
        ("unknown modal context", area("Body", context=None), "com.apple.TextEdit"),
        ("not a text area", area("Body", role="AXWebArea"), "com.apple.TextEdit"),
    ],
)
def test_line_break_anywhere_else_is_a_send(row: str, target: object, bundle: str) -> None:
    d = put(target, "hi\n", bundle)  # type: ignore[arg-type]
    assert d.outcome is Outcome.CONFIRM_MUST and SEND in d.rule_ids, (row, d.rule_ids)


def test_line_break_in_a_terminal_text_area_is_send_and_high_risk() -> None:
    """ADR 0066: the high-risk app is a note now; the line break is still a send and asks once."""
    d = put(area("Shell"), "ls\n", TERMINAL)
    assert d.outcome is Outcome.CONFIRM_MUST
    assert SEND in d.rule_ids and "risk.high_risk_app" not in d.rule_ids
    assert "note:risk.high_risk_app" in d.reasons


@pytest.mark.parametrize("brk", ["\r", " ", "\x85", "\v"])
def test_every_line_break_character_counts(brk: str) -> None:
    d = put(field("To"), f"a{brk}b", "com.apple.TextEdit")
    assert d.outcome is Outcome.CONFIRM_MUST and SEND in d.rule_ids


def test_the_loader_refuses_an_empty_editor_list(tmp_path: Path) -> None:
    text = RULES_FILE.read_text(encoding="utf-8")
    start = text.index("editors = [")
    end = text.index("]", start)
    broken = tmp_path / "confirm.toml"
    broken.write_text(text[:start] + "editors = [" + text[end:], encoding="utf-8")
    with pytest.raises(RulesError):
        load_rules(broken)


def test_the_shipped_editor_list_holds_the_spec_apps() -> None:
    assert {b.casefold() for b in EDITORS} <= default_rules().editors
