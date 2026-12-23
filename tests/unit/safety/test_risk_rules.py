"""F045 rev 2: risk rules as data (safety/rules/risk.toml), strict loading, and stage order."""

import ast
import dataclasses
from pathlib import Path

import pytest

import hc.safety.risk as risk
from hc.safety.fence_text import FenceTextStage
from hc.safety.focus_change import FocusChangeStage
from hc.safety.grant_model import GrantModelStage
from hc.safety.hard_deny import HardDenyStage, RulesError
from hc.safety.label_stage import LabelStage
from hc.safety.name_floor import FLOOR_WORDS, NameFloorStage
from hc.safety.policy_stage import PolicyStage
from hc.safety.private_mode import PrivateModeStage
from hc.safety.return_model import ReturnModelStage
from hc.safety.risk import (
    MIN_HIGH_RISK,
    MIN_PASSWORD_MANAGERS,
    RiskRules,
    RiskStage,
    default_rules,
    load_rules,
    parse_rules,
)
from hc.safety.risk_model import RiskModelStage
from hc.safety.scope import ScopeStage
from hc.safety.stages import AlwaysConfirmStage, default_stages
from unit.safety.risk_support import HIGH_RISK, PASSWORD_MANAGERS

ROOT = Path(__file__).parents[3]
RULES_FILE = ROOT / "brain/hc/safety/rules/risk.toml"


def _broken(old: str, new: str) -> str:
    text = RULES_FILE.read_text()
    assert old in text, old
    return text.replace(old, new)


def _cut(text: str, start: str, end: str = "\n\n") -> str:
    i = text.index(start)
    j = text.find(end, i)
    return text[:i] + (text[j:] if j != -1 else "")


# --- shipped rules --------------------------------------------------------------------------------------


def test_shipped_rules_are_pinned() -> None:
    rules = default_rules()
    assert rules.high_risk == frozenset(b.casefold() for b in HIGH_RISK) == MIN_HIGH_RISK
    assert (
        rules.password_managers == frozenset(b.casefold() for b in PASSWORD_MANAGERS) == MIN_PASSWORD_MANAGERS
    )
    assert rules.password_managers.isdisjoint(rules.high_risk)  # ADR 0067: their own list, always asks
    assert rules.heads_up_words == ("archive", "move", "mark", "flag", "snooze")
    assert rules.mail_apps == frozenset({"com.apple.mail"})
    assert rules.productivity_apps == frozenset({"com.apple.notes", "com.apple.reminders", "com.apple.ical",
                                                 "notion.id"})  # fmt: skip
    assert "AXCheckBox" in rules.toggle_roles
    assert rules.select_words == ("select all",)


def test_rules_are_frozen_and_read_once(monkeypatch: pytest.MonkeyPatch) -> None:
    rules = default_rules()
    with pytest.raises(dataclasses.FrozenInstanceError):
        rules.high_risk = frozenset()  # type: ignore[misc]
    assert type(rules.high_risk) is frozenset and type(rules.heads_up_words) is tuple
    reads: list[int] = []
    original = risk._read_default
    monkeypatch.setattr(risk, "_read_default", lambda: reads.append(1) or original())
    risk.default_rules.cache_clear()
    try:
        stages = [default_stages() for _ in range(3)]
        assert len(reads) == 1
        assert all(s[10].rules is stages[0][10].rules for s in stages)  # grant model at 8, Return model at 9
    finally:
        risk.default_rules.cache_clear()


def test_rewriting_the_file_after_load_changes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "risk.toml"
    path.write_text(RULES_FILE.read_text())
    rules = load_rules(path)
    path.write_text(RULES_FILE.read_text().replace('"com.apple.Terminal",', '"com.apple.TerminalX",'))
    assert "com.apple.terminal" in rules.high_risk


def test_only_the_loaders_read_rules_and_nothing_writes() -> None:
    tree = ast.parse((ROOT / "brain/hc/safety/risk.py").read_text())
    calls = {
        n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
    }
    assert not calls & {"write_text", "write_bytes", "open", "unlink", "rename", "replace", "mkdir", "touch"}
    names = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "open" not in names


# --- strict loading -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("version = 1", "version = 2"),
        ("version = 1", "version = true"),
        ('id = "risk.unsure"', 'id = "risk.unsure_ish"'),
        ('id = "risk.error"', 'id = "risk.error"\nextra = 1'),
        ('id = "risk.error"', 'id = "risk.error"\n\n[surprise]\nid = "risk.surprise"'),
        ('"com.apple.Automator",', '"com apple automator",'),
        ('"com.apple.mail"', '"mail!"'),
        ('"snooze"', '"Snooze"'),
        ('"snooze"', '"resend"'),
        ('"snooze"', '"payload"'),
        ('"snooze"', '"undelete"'),
        ('"snooze"', '"submitted"'),
        ('"select all"', '"select all and send"'),
        ('"AXCheckBox"', '"checkbox"'),
        ('"snooze"', "5"),
        ("[high_risk_app]", "[high_risk_app"),
    ],
)
def test_malformed_or_weakening_rules_are_refused(old: str, new: str) -> None:
    with pytest.raises(RulesError):
        parse_rules(_broken(old, new))


@pytest.mark.parametrize("bundle", [*HIGH_RISK, *PASSWORD_MANAGERS])
def test_dropping_a_minimum_high_risk_app_is_refused(bundle: str) -> None:
    with pytest.raises(RulesError):
        parse_rules(_broken(f'"{bundle}",', ""))


@pytest.mark.parametrize(
    "key",
    [
        "words",
        "toggle_roles",
        "mail_apps",
        "productivity_apps",
        "select_words",
        "erase_menu_words",
        "bundles",
    ],
)
def test_empty_lists_are_refused(key: str) -> None:
    text = RULES_FILE.read_text()
    start = text.index(f"\n{key} = [") + 1
    end = text.index("]", start) + 1
    with pytest.raises(RulesError):
        parse_rules(text[:start] + f"{key} = []" + text[end:])


@pytest.mark.parametrize("table", ["[select_all_erase]", "[high_risk_app]", "[password_manager]", "[error]"])
def test_missing_tables_are_refused(table: str) -> None:
    with pytest.raises(RulesError):
        parse_rules(_cut(RULES_FILE.read_text(), table))


@pytest.mark.parametrize("table", ["[reversible_change]", "[unsure]"])
def test_missing_note_only_tables_are_accepted(table: str) -> None:
    """F187 (ADR 0055): these tables only add notes, so the loader accepts their absence."""
    rules = parse_rules(_cut(RULES_FILE.read_text(), table))
    assert rules.high_risk == MIN_HIGH_RISK


def test_no_shipped_keyword_holds_a_floor_word() -> None:
    rules = default_rules()
    for word in (*rules.heads_up_words, *rules.select_words):
        assert word == word.lower() and not any(f in word for f in FLOOR_WORDS)


def test_a_bad_file_fails_at_construction_not_at_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(risk, "_read_default", lambda: _broken("version = 1", "version = 9"))
    risk.default_rules.cache_clear()
    try:
        with pytest.raises(RulesError):
            default_stages()
    finally:
        risk.default_rules.cache_clear()
    monkeypatch.undo()
    with pytest.raises(TypeError):
        RiskStage("not rules")  # type: ignore[arg-type]
    assert type(default_rules()) is RiskRules


# --- stage order ----------------------------------------------------------------------------------------


def test_risk_sits_after_always_confirm_and_right_before_the_floor() -> None:
    names = [type(s) for s in default_stages()]
    i = names.index(RiskStage)
    assert names[i - 3] is AlwaysConfirmStage and names[i - 2] is GrantModelStage  # music-fixes
    assert names[i - 1] is ReturnModelStage  # return-smart
    # F187: the model part runs last, after the floor, and only once an earlier stage asked for a card
    assert names[i + 1] is NameFloorStage and names[-1] is RiskModelStage
    assert names == [
        HardDenyStage,
        FenceTextStage,
        PolicyStage,
        LabelStage,
        ScopeStage,
        # F063: PreUndoTypingStage (F062's temporary guard) is gone
        PrivateModeStage,
        FocusChangeStage,  # F053
        AlwaysConfirmStage,
        GrantModelStage,  # music-fixes
        ReturnModelStage,  # return-smart
        RiskStage,
        NameFloorStage,
        RiskModelStage,
    ]
