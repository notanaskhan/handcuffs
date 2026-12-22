"""F192 D5 (Rev 1 R4): the pinned launch names load strictly; a weakening edit is refused at start."""

from pathlib import Path

import pytest

from hc.core.catalog import fold
from hc.safety.hard_deny import RulesError
from hc.safety.launch_rules import default_launch_rules, parse_launch_rules

ROOT = Path(__file__).parents[3]
SHIPPED = (ROOT / "brain/hc/safety/rules/launch.toml").read_text(encoding="utf-8")
HIGH_RISK_NAMES = ("Terminal", "iTerm", "Script Editor", "Automator", "Shortcuts", "Installer", "Xcode",
                   "Visual Studio Code", "Cursor", "Zed", "Warp", "Ghostty", "kitty", "WezTerm",
                   "Alacritty")  # fmt: skip


def test_shipped_rules_load() -> None:
    rules = default_launch_rules()
    assert {"handcuffs", "hc-client"} <= rules.never_self
    assert {"system settings", "passwords", "keychain access"} <= rules.never_system
    assert "com.google.chrome" in rules.well_known[fold("Google Chrome")]
    assert rules.well_known[fold("Terminal")] == frozenset({"com.apple.terminal"})
    for name in HIGH_RISK_NAMES:
        assert fold(name) in rules.well_known, name  # every high_risk_app display name is pinned


@pytest.mark.parametrize("dropped", ['"Passwords",', '"System Settings",', '"Keychain Access",'])
def test_required_never_names(dropped: str) -> None:  # M26
    assert dropped in SHIPPED
    with pytest.raises(RulesError):
        parse_launch_rules(SHIPPED.replace(dropped, "", 1))


def test_required_self_name() -> None:
    with pytest.raises(RulesError):
        parse_launch_rules(SHIPPED.replace('self = ["handcuffs", "hc-client"]', 'self = ["hc-client"]'))


SAFARI = '"Safari" = ["com.apple.Safari"]'


@pytest.mark.parametrize(("old", "new"), [
    ("version = 1", "version = 2"),
    ("version = 1", "version = true"),
    ("[well_known]", "[well_known]\nextra = 1\n[other]"),
    (SAFARI, '"Safari" = []'),
    (SAFARI, '"Safari" = ["not a bundle"]'),
    (SAFARI, '"Safari" = ["safari"]'),
    (SAFARI, '"Saf\\u200bari" = ["com.apple.Safari"]'),
    (SAFARI, '"safari " = ["com.apple.Safari"]'),
    (SAFARI, SAFARI + '\n"SAFARI" = ["com.apple.Safari"]'),
    ('self = ["handcuffs", "hc-client"]', "self = []"),
    ('self = ["handcuffs", "hc-client"]', 'self = ["handcuffs", "hc-client"]\nmore = ["x"]'),
    ("version = 1", "version = 1\n[extra]\nx = 1"),
])  # fmt: skip
def test_bad_edits_are_refused(old: str, new: str) -> None:
    assert old in SHIPPED
    with pytest.raises(RulesError):
        parse_launch_rules(SHIPPED.replace(old, new, 1))


def test_not_toml_is_refused() -> None:
    with pytest.raises(RulesError):
        parse_launch_rules("version = = 1")
