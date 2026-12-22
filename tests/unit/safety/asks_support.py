"""ADR 0067 (human 2026-12-22): delete, quit, high-risk apps, select-all-erase and long-text taps just run by
default. Tests of those classes' own mechanics (and of card plumbing that uses them as the asking action) run
with every `[asks]` switch on, the one-switch way back; the policy itself is pinned in
`test_autonomy_policy.py`."""

import dataclasses

import pytest

from hc.safety import confirm_rules
from hc.safety.confirm_rules import Asks, ConfirmRules

ALL_ASKS = Asks(delete=True, quit=True, high_risk_app=True, select_all_erase=True, unreadable=True)


def asking_rules() -> ConfirmRules:
    return dataclasses.replace(confirm_rules.default_rules(), asks=ALL_ASKS)


def asks_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every stage built after this reads the shipped confirm rules with every `[asks]` switch on."""
    rules = asking_rules()
    monkeypatch.setattr(confirm_rules, "default_rules", lambda: rules)
