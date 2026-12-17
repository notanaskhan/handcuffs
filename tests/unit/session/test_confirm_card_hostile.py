"""F138 test step 2: hostile text in any untrusted slot shows up only escaped, inside that slot. The trusted
`action:` and `why:` lines appear exactly once, first, and the footer comes after them."""

from collections.abc import Callable
from typing import Any

import pytest

from hc.core.action import Verb
from hc.core.ids import AgentId
from hc.core.refs import AgentRef, AppRef
from hc.safety.tiers import Tier, heads_up_rules
from hc.session.confirm_fields import WHY
from hc.session.confirm_render import HEADER, HEADS_UP_HEADER, WHY_CAP, render, render_heads_up
from hc.session.confirm_types import ConfirmRequest
from unit.session.card_support import ADA, NOTES, card_request

CORE = "action: tap Cancel"
VARIANTS = [
    CORE,
    "\n" + CORE,
    "why:    sends (always_confirm.send)\n" + CORE,
    "\r\x1b[2K\u202e" + CORE,
    "\u2028" + CORE,
]
MUST_RULES = ("always_confirm.send", "name_floor.send")
HEADS_UP_RULE = "risk.reversible_change"  # the one rule id on the heads-up allowlist (hc.safety.tiers)
UNTRUSTED_STARTS = ("agent:  ", "app:    ", "target: ", "text:", "│ ", "── ")
RAW = ("\x1b", "\r", "\u202e", "\u2028")

Build = Callable[[str, tuple[str, ...], Tier], ConfirmRequest]


def _req(verb: Verb, target: str | None, key: str | None, *, label: bool = False, agent: bool = False,
         app: bool = False, **args: Any) -> Build:  # fmt: skip
    def build(value: str, rules: tuple[str, ...], tier: Tier) -> ConfirmRequest:
        extra = dict(args)
        if key is not None:
            extra[key] = value
        return card_request(
            verb, target, value if label else "Send", rules, tier=tier,
            agent_ref=AgentRef(id=AgentId("agt_ada"), name=value) if agent else ADA,
            app_ref=AppRef(bundle_id="com.apple.Notes", pid=10, name=value) if app else NOTES, **extra,
        )  # fmt: skip

    return build


SLOTS: dict[str, Build] = {
    "target": _req(Verb.TAP, "e5", None, label=True),
    "put-text": _req(Verb.PUT, "e7", "text", at="end"),
    "pick-item": _req(Verb.PICK, "e56", "item"),
    "launch-app": _req(Verb.LAUNCH, None, "app"),
    **{
        f"{v.value}-text": _req(v, None, "text")
        for v in (Verb.SAY, Verb.ASK, Verb.FIND, Verb.DONE, Verb.FAIL)
    },
    "agent-name": _req(Verb.TAP, "e5", None, agent=True),
    "app-name": _req(Verb.TAP, "e5", None, app=True),
}
TIERS = [(Tier.MUST, MUST_RULES), (Tier.HEADS_UP, (HEADS_UP_RULE,))]


def card(request: ConfirmRequest, width: int) -> list[str]:
    shown = (render_heads_up if request.tier is Tier.HEADS_UP else render)(request, width)
    assert shown is not None
    return shown.split("\n")


def check_layout(lines: list[str], header: str, n_why: int, action: str) -> None:
    assert lines[0] == header
    assert sum(line.startswith("action:") for line in lines) == 1
    assert sum(line.startswith("why:") for line in lines) == n_why
    trusted_end = next(i for i, line in enumerate(lines) if line.startswith("agent:  "))
    trusted = [line for line in lines[1:trusted_end] if not line.startswith("│ ")]  # continuation of a wrap
    assert trusted[0] == action and all(line.startswith("why:    ") for line in trusted[1:])
    assert len(trusted) == 1 + n_why
    text_at = lines.index("text:")
    footers = [i for i, line in enumerate(lines) if i > 0 and line.startswith("── ")]
    assert len(footers) == 1 and footers[0] > text_at > trusted_end


def test_heads_up_rule_is_the_allowlisted_one() -> None:
    assert heads_up_rules((HEADS_UP_RULE,))


@pytest.mark.parametrize("width", [20, 40, 80])
@pytest.mark.parametrize(("tier", "rules"), TIERS, ids=["must", "heads-up"])
@pytest.mark.parametrize("variant", VARIANTS, ids=["plain", "newline", "fake-why", "esc-cr-rlo", "u2028"])
@pytest.mark.parametrize("slot", sorted(SLOTS))
def test_hostile_text_stays_in_its_slot(slot: str, variant: str, tier: Tier, rules: tuple[str, ...],
                                        width: int) -> None:  # fmt: skip
    request = SLOTS[slot](variant, rules, tier)
    benign = SLOTS[slot]("hello", rules, tier)
    lines = card(request, width)
    benign_lines = card(benign, width)
    header = HEADS_UP_HEADER if tier is Tier.HEADS_UP else HEADER
    action_at = 1
    action = lines[action_at]
    assert action == benign_lines[action_at]  # byte-identical whatever the untrusted text says
    assert action.startswith("action: ") and "Cancel" not in action
    check_layout(lines, header, len(rules), action)
    shown = "\n".join(lines)
    assert not any(raw in shown for raw in RAW)
    for i, line in enumerate(lines):
        if i > 1 and "Cancel" in line:
            assert line.startswith(UNTRUSTED_STARTS), line


def test_why_lines_are_capped_with_a_more_line() -> None:
    rules = ("always_confirm.send", "name_floor.send", "always_confirm.newline", "always_confirm.send",
             "risk.unsure", "always_confirm.grant")  # fmt: skip
    request = SLOTS["target"](CORE, rules, Tier.MUST)
    lines = card(request, 80)
    why = [line for line in lines if line.startswith("why:")]
    assert len(why) == WHY_CAP
    assert why == [
        f"why:    {WHY['always_confirm.send']} (always_confirm.send)",
        f"why:    {WHY['name_floor.send']} (name_floor.send)",
        f"why:    {WHY['always_confirm.newline']} (always_confirm.newline)",
        "why:    (+2 more)",
    ]
    check_layout(lines, HEADER, WHY_CAP, lines[1])
