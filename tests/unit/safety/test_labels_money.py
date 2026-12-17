"""F040 security re-check: more money shapes, control values, more editing items."""

import pytest

from hc.safety.gate import Outcome
from hc.safety.intent import TargetInfo
from unit.safety.gate_support import action
from unit.safety.label_support import ALL_ON, BUTTON, POPUP, gctx, off, pick
from unit.safety.label_support import stage as run

DENY, ALLOW = Outcome.DENY, Outcome.ALLOW


@pytest.mark.parametrize(
    "label",
    ["1,299", "1,299.00", "1.299,00", "Total 12,345,678", "\U0001f4b250", "\U0001f4b0 50", "50 \U0001f4b0",
     "4٫99", "499", "1234", "４９９", "Order 1,299"],
)  # fmt: skip
@pytest.mark.parametrize("how", ["tap", "pick"])
def test_more_money_shapes_deny_with_spends_off(label: str, how: str) -> None:
    if how == "tap":
        r = run(action(), gctx(off("spends"), e1=TargetInfo(BUTTON, label)))
    else:
        r = run(pick(label), gctx(off("spends"), e1=TargetInfo(POPUP, "Actions")))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.spends",))


@pytest.mark.parametrize("label", ["Page 3 of 10", "Version 2", "Step 12", "Open 2.1", "Tab 1"])
def test_small_numbers_and_versions_are_not_money(label: str) -> None:
    assert run(action(), gctx(off("spends"), e1=TargetInfo(BUTTON, label))).outcome is ALLOW


@pytest.mark.parametrize("label", ["1,299", "499", "\U0001f4b250"])
def test_money_shapes_need_spends_off(label: str) -> None:
    assert run(action(), gctx(ALL_ON, e1=TargetInfo(BUTTON, label))).outcome is ALLOW
    assert run(action(), gctx(off("types"), e1=TargetInfo(BUTTON, label))).outcome is ALLOW


@pytest.mark.parametrize("value", ["$4.99", "1,299", "499", "Buy"])
def test_the_controls_value_is_read_for_money(value: str) -> None:
    t = TargetInfo(BUTTON, "Continue", value=value)
    r = run(action(), gctx(off("spends"), e1=t))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.spends",))


@pytest.mark.parametrize("name", ["sends", "spends"])
def test_an_unfamiliar_value_is_unknown(name: str) -> None:
    r = run(action(), gctx(off(name), e1=TargetInfo(POPUP, "Font", value="Envoyer")))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.unknown",))


def test_a_plain_value_passes() -> None:
    t = TargetInfo(BUTTON, "Continue", value="Open")
    assert run(action(), gctx(off("spends"), e1=t)).outcome is ALLOW


@pytest.mark.parametrize(
    "label",
    ["Clear", "Insert", "Transformations", "Transform", "Make Upper Case", "Make Lower Case", "Capitalize",
     "Substitutions", "Replace", "Bold", "Format", "Uppercase", "Lowercase"],
)  # fmt: skip
@pytest.mark.parametrize("how", ["tap", "pick"])
def test_more_editing_items_deny_with_types_off(label: str, how: str) -> None:
    if how == "tap":
        r = run(action(), gctx(off("types"), e1=TargetInfo("AXMenuItem", label)))
    else:
        r = run(pick(label), gctx(off("types"), e1=TargetInfo(POPUP, "Edit")))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.types",))


@pytest.mark.parametrize("label", ["USD 5", "4.99 USD", "1,299", "499", "5 eur", "EUR 1.299,00"])
def test_code_and_price_paths_give_label_spends_on_their_own(label: str) -> None:
    """Not label.unknown: the money reading, not the unfamiliar-word fallback, must decide these."""
    r = run(action(), gctx(off("spends"), e1=TargetInfo(BUTTON, label)))
    assert (r.outcome, r.rule_ids) == (DENY, ("label.spends",))
    assert r.reasons == ("label:spends",)
