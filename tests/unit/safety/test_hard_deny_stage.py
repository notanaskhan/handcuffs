"""F192 Rev 1 R1: the hard-deny stage checks the resolved launch id again, casefolded, against its own self
and system lists (a mixed-case id like com.apple.Passwords must still match the folded list)."""

from typing import Any

import pytest

import hc.safety.hard_deny as hd
from hc.safety.gate import Outcome
from hc.safety.hard_deny import HardDenyStage, default_rules
from unit.safety.launch_support import ctx, launch

RESOLVED = [("com.apple.Passwords", hd.SYSTEM), ("com.apple.SecurityAgent", hd.SYSTEM),
            ("dev.handcuffs.Client", hd.SELF), ("Dev.Handcuffs", hd.SELF)]  # fmt: skip


@pytest.mark.parametrize(("resolved", "rule"), RESOLVED)
def test_stage_rechecks_the_resolved_id(resolved: str, rule: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """M30: monkeypatched launch_target returns a mixed-case never id; the stage still denies it."""

    def target(action: Any, context: Any, rules: Any = None) -> tuple[str, None]:
        return resolved, None

    monkeypatch.setattr(hd, "launch_target", target)
    got = HardDenyStage(default_rules())(launch("Google Chrome"), ctx())
    assert got.outcome is Outcome.DENY and got.rule_ids == (rule,)


def test_stage_allows_an_ordinary_resolved_id() -> None:
    assert HardDenyStage(default_rules())(launch("Google Chrome"), ctx()).outcome is Outcome.ALLOW


def test_stage_needs_launch_rules() -> None:
    with pytest.raises(TypeError):
        HardDenyStage(default_rules(), launch="rules")  # type: ignore[arg-type]
