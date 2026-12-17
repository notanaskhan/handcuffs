"""fix-focus-flag: the shown resolver plus hard-deny on FixtureApp-shaped tables (live batch B, 2026-12-18).

The client now flags `focused` on the app's AXFocusedUIElement only, so a FixtureApp observation shows one
focused row and key combos can be judged. The brain's rule is unchanged (defence in depth): several focused
rows still count as unknown focus, so non-safe keys are denied.
"""

from typing import Any

import hc.safety.hard_deny as hd
from hc.core.action import Action, Verb
from hc.core.ids import ActionId, AgentId
from hc.core.refs import AgentRef, AppRef
from hc.observe.table import ElementTable, Row
from hc.safety.gate import GateContext, Mode, Outcome
from hc.safety.hard_deny import HardDenyStage, default_rules
from hc.session.resolver import ShownResolver

AGENT = AgentRef(id=AgentId("agt_1"), name="A")
FIXTURE = AppRef(bundle_id="dev.hcfixture.FixtureApp", pid=20, name="FixtureApp")
FOCUS = frozenset({"enabled", "focused", "editable"})


def _cells(focused: bool) -> tuple[Row, ...]:
    flags = frozenset({"focused"}) if focused else frozenset()
    return tuple(
        Row(f"e{i + 2}", "AXCell", f"Row {i}", flags=flags, fingerprint=f"fp_{i + 2:016x}") for i in range(15)
    )


def _resolver(title_focused: bool, cells_focused: bool, title_secure: bool = False) -> ShownResolver:
    title = Row("e1", "AXTextField", "Title", None if title_secure else "draft",
                flags=FOCUS if title_focused else frozenset({"enabled", "editable"}), secure=title_secure,
                fingerprint="fp_00000000000000f1")  # fmt: skip
    rows = (title, *_cells(cells_focused))
    table = ElementTable(7, "FixtureApp", "FixtureApp", True, "ok", "ax_rich", rows)
    resolver = ShownResolver()
    resolver.load(table, frozenset(row.ref for row in rows))
    return resolver


def _keys(resolver: ShownResolver, combo: str) -> tuple[Outcome, tuple[str, ...], tuple[str, ...]]:
    action = Action(
        id=ActionId.new(), agent=AGENT, app=FIXTURE, verb=Verb.KEYS, target=None, args={"combo": combo}
    )
    context: Any = GateContext(resolver=resolver, mode=Mode.LIVE, allowed_apps=(FIXTURE,))
    result = HardDenyStage(default_rules())(action, context)
    return result.outcome, result.rule_ids, result.reasons


def test_one_focused_non_secure_row_allows_a_key_combo() -> None:
    resolver = _resolver(title_focused=True, cells_focused=False)
    assert resolver.focused() is not None and resolver.focused_fingerprint() == "fp_00000000000000f1"
    assert _keys(resolver, "cmd+b") == (Outcome.ALLOW, (), ())


def test_several_focused_rows_still_count_as_unknown_and_deny() -> None:
    resolver = _resolver(title_focused=True, cells_focused=True)  # the pre-fix FixtureApp observation
    assert resolver.focused() is None and resolver.focused_fingerprint() is None
    assert _keys(resolver, "cmd+b") == (Outcome.DENY, (hd.SECURE,), ("secure-unknown",))
    assert _keys(resolver, "tab") == (Outcome.ALLOW, (), ())  # safe navigation keys stay allowed


def test_one_focused_secure_row_denies_a_key_combo() -> None:
    resolver = _resolver(title_focused=True, cells_focused=False, title_secure=True)
    assert _keys(resolver, "cmd+v") == (Outcome.DENY, (hd.SECURE,), ("secure-target",))


def test_no_focused_row_denies_a_key_combo() -> None:
    resolver = _resolver(title_focused=False, cells_focused=False)
    assert _keys(resolver, "cmd+b") == (Outcome.DENY, (hd.SECURE,), ("secure-unknown",))
