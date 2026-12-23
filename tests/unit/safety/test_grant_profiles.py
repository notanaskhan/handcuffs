"""F137 contract sections 6 and 12: a grant is must-approve under every label profile, and stricter-only.

Every decision here comes from the real Gate(stages_without_pre_undo()).
"""

import asyncio
import dataclasses
import itertools

import pytest

from hc.core.action import Action
from hc.decide.checks import DecisionChecks
from hc.safety.gate import STRICTNESS, Gate, GateDecision, Mode, Outcome
from hc.safety.tiers import Tier, tier_for
from unit.decide.check_support import CountingProvider, answering, checks
from unit.safety.grant_support import (
    GRANT,
    PERMISSION,
    Resolver,
    button,
    ctx,
    keys,
    labels,
    outcome,
    pick,
    put,
    tap,
)
from unit.safety.stage_support import stages_without_pre_undo

POSITIVES: dict[str, tuple[Action, Resolver]] = {
    "allow": (tap(), Resolver(e1=button("Allow"))),
    "authorize": (tap(), Resolver(e1=button("Authorize Acme"))),
    "install": (tap(), Resolver(e1=button("Install"))),
    "download": (tap(), Resolver(e1=button("Download"))),
    "run": (tap(), Resolver(e1=button("Run"))),
    "ok_sheet": (tap(), Resolver(e1=button("OK", context="sheet"))),
    "open_dialog": (tap(), Resolver(e1=button("Open", context="dialog"))),
    "continue_consent": (tap(), Resolver(e1=button("Continue", context="consent"))),
    "pick_allow": (pick("Allow"), Resolver(e1=button("Camera", role="AXPopUpButton"))),
    "space_allow": (keys("space"), Resolver(focus=button("Allow"))),
    "return_sheet": (keys("return"), Resolver(focus=button("Name", role="AXTextField", context="sheet"))),
    "put_newline_sheet": (put("a\nb"), Resolver(e1=button("Name", role="AXTextField", context="sheet"))),
    "unreadable_sheet": (tap(), Resolver(e1=button("Zezwól", context="sheet"))),
}
PERMISSIONS = frozenset(
    {"ok_sheet", "open_dialog", "continue_consent"}
)  # docs/policy.md: deny.permission_prompt
PROFILES = list(itertools.product([False, True], repeat=4))


def decide(a: Action, r: Resolver, mode: Mode, flags: tuple[bool, ...], chk: DecisionChecks | None = None
           ) -> GateDecision:  # fmt: skip
    c = dataclasses.replace(ctx(r, mode=mode, lab=labels(*flags)), checks=chk)
    return asyncio.run(Gate(stages_without_pre_undo()).decide(a, c))


@pytest.mark.parametrize("name", sorted(POSITIVES))
@pytest.mark.parametrize(
    "flags", PROFILES, ids=lambda f: "".join("RTSP"[i] if on else "-" for i, on in enumerate(f))
)
@pytest.mark.parametrize("mode", [Mode.LIVE, Mode.REHEARSAL])
def test_a_grant_is_never_allowed_or_heads_up_under_any_profile(name: str, flags: tuple[bool, ...],
                                                                 mode: Mode) -> None:  # fmt: skip
    a, r = POSITIVES[name]
    d = decide(a, r, mode, flags)
    assert outcome(d) in (Outcome.CONFIRM_MUST, Outcome.DENY), (name, d.rule_ids)
    # music-fixes: an unreadable label alone is the grant model stage's, which skips after a deny
    assert (
        GRANT in d.rule_ids
        or (name == "unreadable_sheet" and outcome(d) is Outcome.DENY)
        or (name in PERMISSIONS and PERMISSION in d.rule_ids and outcome(d) is Outcome.DENY)
    ), d.rule_ids
    assert tier_for(d) is Tier.MUST
    if all(flags):  # policy 2026-12-23: a permission prompt (a grant word in a dialog) is denied
        assert outcome(d) is (Outcome.DENY if name in PERMISSIONS else Outcome.CONFIRM_MUST)


ANSWERS = {
    "offline": lambda: checks(None),
    "no_risk": lambda: checks(answering("no_risk")),
    "ask": lambda: checks(answering("ask")),
    "deny": lambda: checks(answering("deny")),
    "maybe": lambda: checks(answering("maybe")),
    "provider_down": lambda: checks(CountingProvider([])),
}


@pytest.mark.parametrize("name", sorted(POSITIVES))
@pytest.mark.parametrize("answer", sorted(ANSWERS))
def test_a_decision_model_never_lowers_a_grant(name: str, answer: str) -> None:
    a, r = POSITIVES[name]
    on = (True, True, True, True)
    base = decide(a, r, Mode.LIVE, on)
    got = decide(a, r, Mode.LIVE, on, ANSWERS[answer]())
    assert STRICTNESS[outcome(got)] >= STRICTNESS[outcome(base)]
    assert (GRANT in got.rule_ids or PERMISSION in got.rule_ids) and set(base.rule_ids) <= set(got.rule_ids)
