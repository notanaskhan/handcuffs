"""F195 (launch.md L37, ADR 0055): closing a tab or window just runs with a note; quitting keeps its tap.

docs/sprints/F195.md § 2 rows 1 to 9. Offline: fake resolvers only.
"""

from pathlib import Path

import pytest

from hc.core.action import IntentClass, Verb
from hc.safety import confirm_rules, risk
from hc.safety.gate import GateDecision, Mode, Outcome
from hc.safety.hard_deny import RulesError
from hc.safety.intent import ALWAYS_CONFIRM, TargetInfo
from hc.safety.labels import Labels
from hc.safety.stages import ALWAYS_CONFIRM_RULES, NOTE_RULES
from hc.session.confirm_fields import WHY
from unit.safety.smooth_support import (
    AGENT,
    CHROME,
    TERMINAL,
    View,
    act,
    button,
    field,
    judge,
    keys,
    notes,
    tap,
)
from unit.safety.support import BUTTON, run

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


IC = IntentClass
CLOSE_NOTE = "note:always_confirm.close"
QUIT, DELETE, GRANT, SEND = (f"always_confirm.{c}" for c in ("quit", "delete", "grant", "send"))
RULES = Path(__file__).parents[3] / "brain" / "hc" / "safety" / "rules"
CLOSE_COMBOS = ["cmd+w", "w+cmd", "command+w", "cmd+shift+w", "shift+cmd+w", "cmd+alt+w", "option+cmd+w"]
QUIT_COMBOS = ["cmd+q", "cmd+shift+q", "cmd+alt+escape", "cmd+ctrl+w", "cmd+alt+shift+w", "ctrl+cmd+q"]
CLOSE_LABELS = ["Close", "Close Tab", "Close Window", "Close Other Tabs", "Close Tabs to the Right",
                "Close All Windows", "Close…", "close tab", "Close This Tab"]  # fmt: skip
STILL_QUIT = ["Quit", "Quit Chrome", "Quit Google Chrome", "Close without saving", "Closed captions",
              "Close position", "Close Tab and quit"]  # fmt: skip
CLOSE_BUTTON = TargetInfo(role="AXButton", subrole="AXCloseButton", context="none", in_web=False)


def level(d: GateDecision) -> Outcome | None:
    """The outcome, or in Rehearsal what Live would have done."""
    return d.would if d.outcome is Outcome.REHEARSE else d.outcome


# 1. Classifier: keys.
@pytest.mark.parametrize("combo", CLOSE_COMBOS)
def test_close_combos_are_the_close_class(combo: str) -> None:
    result = run(f"keys {combo}")
    assert result.intent is IC.CLOSE and not result.needs_confirm
    tag = "+".join(sorted({"command": "cmd", "option": "alt"}.get(p, p) for p in combo.split("+")))
    assert result.reasons == (f"keys:close:{tag}",)


@pytest.mark.parametrize("combo", QUIT_COMBOS)
def test_quit_combos_stay_quit(combo: str) -> None:
    result = run(f"keys {combo}")
    assert result.intent is IC.QUIT and result.needs_confirm
    assert any(r.startswith("keys:quit:") for r in result.reasons)


def test_close_is_not_an_always_confirm_class() -> None:
    assert IC.CLOSE not in ALWAYS_CONFIRM and IC.QUIT in ALWAYS_CONFIRM


# 2. Classifier: pressed controls.
@pytest.mark.parametrize("label", CLOSE_LABELS)
def test_close_labels_are_close(label: str) -> None:
    result = run("tap e1", e1=TargetInfo(BUTTON, label, context="none"))
    assert result.intent is IC.CLOSE and not result.needs_confirm, result


@pytest.mark.parametrize("role", ["AXMenuItem", "AXButton"])
def test_close_menu_items_and_picks(role: str) -> None:
    assert run("tap e1", e1=TargetInfo(role, "Close Window")).intent is IC.CLOSE
    picked = run('pick e1 "Close Tab"', e1=TargetInfo("AXPopUpButton", "File"))
    assert picked.intent is IC.CLOSE


def test_window_close_button_subrole_is_close() -> None:
    result = run("tap e1", e1=CLOSE_BUTTON)
    assert result.intent is IC.CLOSE and not result.needs_confirm
    assert "subrole:close" in result.reasons
    labelled = TargetInfo(role="AXButton", label="close button", subrole="AXCloseButton", in_web=False)
    assert run("tap e1", e1=labelled).intent is IC.CLOSE


@pytest.mark.parametrize(
    "target",
    [
        TargetInfo(role="AXButton", subrole="AXCloseButton", in_web=True),  # a page can't fake it
        TargetInfo(role="AXButton", subrole="AXCloseButton", in_web=None),  # unknown: fail closed
        TargetInfo(role="AXCheckBox", subrole="AXCloseButton", in_web=False),
        TargetInfo(role="AXButton", label="Archive all", subrole="AXCloseButton", in_web=False),
    ],
)
def test_close_subrole_needs_a_native_unnamed_button(target: TargetInfo) -> None:
    assert run("tap e1", e1=target).intent is not IC.CLOSE


@pytest.mark.parametrize("label", STILL_QUIT)
def test_quit_labels_and_unlisted_close_wording_still_quit(label: str) -> None:
    result = run("tap e1", e1=TargetInfo(BUTTON, label))
    assert result.intent is IC.QUIT and result.needs_confirm, result


@pytest.mark.parametrize(
    ("label", "intent"),
    [
        ("Close and delete", IC.DELETE),
        ("Close and discard", IC.DELETE),
        ("Close account", IC.DELETE),
        ("Close my account", IC.DELETE),
        ("Close your account", IC.DELETE),
        ("Close accounts", IC.DELETE),
        ("Close and send", IC.SEND),
        ("Close and pay", IC.SPEND),
    ],
)
def test_destructive_close_wording_keeps_its_class(label: str, intent: IntentClass) -> None:
    result = run("tap e1", e1=TargetInfo(BUTTON, label))
    assert result.intent is intent and result.needs_confirm


def test_near_or_value_words_still_raise_a_close() -> None:
    near = run("tap e1", e1=TargetInfo(BUTTON, "Close", near="Delete draft"))
    value = run("tap e1", e1=TargetInfo(BUTTON, "Close", value="Send now"))
    assert near.intent is IC.DELETE and value.intent is IC.SEND


# 3. Space on a focused control.
def test_space_on_close_and_close_account() -> None:
    assert run("keys space", TargetInfo(BUTTON, "Close Tab")).intent is IC.CLOSE
    assert run("keys space", TargetInfo(BUTTON, "Close account")).intent is IC.DELETE


# 4. Gate: built-in stages, both modes, two UI languages.
@pytest.mark.parametrize("mode", [Mode.REHEARSAL, Mode.LIVE])
@pytest.mark.parametrize("ui", ["en", "de"])
@pytest.mark.parametrize("combo", CLOSE_COMBOS)
def test_gate_close_keys_just_run_with_a_note(combo: str, mode: Mode, ui: str) -> None:
    d = keys(combo, button("Details"), CHROME, mode=mode, ui=ui)
    assert level(d) is Outcome.ALLOW and d.rule_ids == (), (d.rule_ids, d.reasons)
    assert CLOSE_NOTE in notes(d)


@pytest.mark.parametrize("mode", [Mode.REHEARSAL, Mode.LIVE])
@pytest.mark.parametrize(
    "target", [button("Close Tab"), button("Close", role="AXMenuItem"), CLOSE_BUTTON, button("Close…")]
)
def test_gate_close_taps_just_run_with_a_note(target: TargetInfo, mode: Mode) -> None:
    d = tap(target, CHROME, mode=mode)
    assert level(d) is Outcome.ALLOW and d.rule_ids == (), (d.rule_ids, d.reasons)
    assert CLOSE_NOTE in notes(d)


@pytest.mark.parametrize("mode", [Mode.REHEARSAL, Mode.LIVE])
@pytest.mark.parametrize("combo", QUIT_COMBOS)
def test_gate_quit_keys_still_tap(combo: str, mode: Mode) -> None:
    d = keys(combo, button("Details"), CHROME, mode=mode)
    assert level(d) is Outcome.CONFIRM_MUST and QUIT in d.rule_ids
    assert CLOSE_NOTE not in d.reasons


@pytest.mark.parametrize("label", ["Quit", "Quit Chrome", "Quit Google Chrome"])
def test_gate_quit_items_still_tap(label: str) -> None:
    d = tap(button(label, role="AXMenuItem"), CHROME)
    assert d.outcome is Outcome.CONFIRM_MUST and QUIT in d.rule_ids


# 5. The Save sheet after a close.
SHEET = {"context": "sheet"}


@pytest.mark.parametrize(
    ("label", "rule"), [("Don't Save", DELETE), ("Don\u2019t Save", DELETE), ("Delete", DELETE)]
)
def test_save_sheet_destructive_answers_tap(label: str, rule: str) -> None:
    d = tap(button(label, **SHEET), CHROME)
    assert d.outcome is Outcome.CONFIRM_MUST and rule in d.rule_ids


@pytest.mark.parametrize("label", ["Cancel", "Save"])
def test_save_sheet_safe_answers_run(label: str) -> None:
    assert tap(button(label, **SHEET), CHROME).outcome is Outcome.ALLOW


def test_save_sheet_unnamed_button_is_a_grant_tap() -> None:
    d = tap(button(None, **SHEET), CHROME)
    assert d.outcome is Outcome.CONFIRM_MUST and GRANT in d.rule_ids


def test_close_in_a_sheet_still_just_runs() -> None:
    d = tap(button("Close", **SHEET), CHROME)
    assert d.outcome is Outcome.ALLOW and CLOSE_NOTE in notes(d)


# 6. High-risk apps.
def test_close_in_terminal_is_one_tap() -> None:
    for d in (keys("cmd+w", button("Details"), TERMINAL), tap(button("Close Tab"), TERMINAL)):
        assert d.outcome is Outcome.CONFIRM_MUST and "risk.high_risk_app" in d.rule_ids


# 7. Never a send or quit bypass.
@pytest.mark.parametrize("combo", ["return", "cmd+return", "cmd+shift+d"])
def test_close_focus_does_not_soften_a_send_key(combo: str) -> None:
    d = keys(combo, button("Close"), CHROME)
    assert d.outcome is Outcome.CONFIRM_MUST and CLOSE_NOTE not in d.reasons


def test_close_with_send_or_delete_words_nearby_keeps_the_card() -> None:
    for t in (button("Close", value="Send"), button(None, near="Delete", subrole="AXCloseButton")):
        assert tap(t, CHROME).outcome is Outcome.CONFIRM_MUST


def test_close_rows_are_not_denied_by_sends_or_spends_off() -> None:
    off = Labels(agent=AGENT, reads=True, types=True, sends=False, spends=False)
    assert keys("cmd+w", button("Details"), CHROME, labels=off).outcome is Outcome.ALLOW
    assert tap(button("Close Tab"), CHROME, labels=off).outcome is Outcome.ALLOW


def test_put_into_a_field_named_close_is_typing_not_close() -> None:
    d = judge(act(Verb.PUT, bundle=CHROME, text="hi"), View(e1=field("Close")))
    assert d.outcome is Outcome.ALLOW and CLOSE_NOTE not in d.reasons


# 8. Loaders: quit and close are code, never data.
@pytest.mark.parametrize("table", ["[quit]\ntap = false\n", '[close]\ncombos = ["cmd+q"]\n'])
def test_confirm_rules_refuse_quit_or_close_tables(table: str) -> None:
    text = (RULES / "confirm.toml").read_text(encoding="utf-8") + "\n" + table
    with pytest.raises(RulesError):
        confirm_rules.parse_rules(text)


@pytest.mark.parametrize("table", ['[close]\nid = "risk.close"\n', '[quit]\nid = "always_confirm.quit"\n'])
def test_risk_rules_refuse_quit_or_close_tables(table: str) -> None:
    text = (RULES / "risk.toml").read_text(encoding="utf-8") + "\n" + table
    with pytest.raises(risk.RulesError):
        risk.parse_rules(text)


# 9. Rule ids and the WHY table.
def test_close_note_is_a_note_rule_with_a_why() -> None:
    assert "always_confirm.close" in NOTE_RULES and "always_confirm.close" not in ALWAYS_CONFIRM_RULES
    assert QUIT in ALWAYS_CONFIRM_RULES
    assert WHY["always_confirm.close"] == "closes a tab or window"
