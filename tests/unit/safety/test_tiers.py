"""F044: which decisions may use the heads-up tier (docs/sprints/F044.md § 1, rev 2 item 6)."""

import asyncio
import itertools
import random
import re
from pathlib import Path

import pytest

import hc.safety
from hc.core.action import Verb
from hc.safety.gate import Gate, GateDecision, Mode, Outcome
from hc.safety.intent import TargetInfo
from hc.safety.risk import REVERSIBLE
from hc.safety.tiers import HEADS_UP_RULES, MUST_RULES, Tier, check_allowlist, heads_up_rules, tier_for
from unit.safety.risk_support import MAIL, NOTES, TERMINAL, act, ctx, keys, new_gate
from unit.safety.rule_ids import DENY_RULES, KNOWN_RULE_IDS, MUST_RULE_IDS
from unit.safety.ticket_support import Fixed, live_ctx
from unit.safety.ticket_support import act as ticket_act

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


HEADS_UP = Outcome.CONFIRM_HEADS_UP
RULE_LITERAL = re.compile(r"""["']((?:deny|label|risk|always_confirm|name_floor|gate)\.[a-z0-9_]+)["']""")


def decision(outcome: Outcome, rule_ids: tuple[str, ...], mode: Mode = Mode.LIVE) -> GateDecision:
    a = ticket_act()
    return GateDecision("dec_1", a.id, a.agent, a.app, mode, outcome, None, rule_ids, (), 0.0)


def expected(outcome: Outcome, rule_ids: tuple[str, ...], mode: Mode) -> Tier:
    ok = mode is Mode.LIVE and outcome is HEADS_UP and bool(rule_ids) and set(rule_ids) <= {REVERSIBLE}
    return Tier.HEADS_UP if ok else Tier.MUST


def test_known_rule_ids_cover_every_rule_id_in_safety() -> None:
    root = Path(hc.safety.__file__).parent
    found = {m for p in root.rglob("*.py") for m in RULE_LITERAL.findall(p.read_text())}
    found |= {f"name_floor.{w}" for w in ("send", "delete", "pay", "submit")}
    assert found - {"risk.toml", "hard_deny.toml"} <= KNOWN_RULE_IDS


def test_heads_up_allowlist_is_only_reversible_change() -> None:
    assert frozenset({REVERSIBLE}) == HEADS_UP_RULES
    assert HEADS_UP_RULES.isdisjoint(MUST_RULE_IDS) and HEADS_UP_RULES.isdisjoint(DENY_RULES)
    assert MUST_RULE_IDS <= MUST_RULES and HEADS_UP_RULES.isdisjoint(MUST_RULES)


@pytest.mark.parametrize(
    "doctored", [frozenset(), frozenset({REVERSIBLE, "always_confirm.send"}), frozenset({"name_floor.pay"}),
                 frozenset({"risk.unsure"}), frozenset({"deny.self"}), frozenset({"x.unknown"})],
)  # fmt: skip
def test_a_doctored_allowlist_is_refused(doctored: frozenset[str]) -> None:
    with pytest.raises(RuntimeError):
        check_allowlist(doctored)


def test_tier_for_is_heads_up_only_for_live_allowlisted_heads_up() -> None:
    assert tier_for(decision(HEADS_UP, (REVERSIBLE,))) is Tier.HEADS_UP
    assert tier_for(decision(HEADS_UP, (REVERSIBLE, REVERSIBLE))) is Tier.HEADS_UP
    assert tier_for(decision(HEADS_UP, ())) is Tier.MUST
    assert tier_for(decision(HEADS_UP, (REVERSIBLE,), Mode.REHEARSAL)) is Tier.MUST
    assert tier_for(decision(Outcome.CONFIRM_MUST, (REVERSIBLE,))) is Tier.MUST
    assert tier_for(decision(HEADS_UP, (REVERSIBLE, "risk.unsure"))) is Tier.MUST
    assert tier_for(object()) is Tier.MUST and tier_for(None) is Tier.MUST
    assert not heads_up_rules([REVERSIBLE]) and not heads_up_rules(()) and heads_up_rules((REVERSIBLE,))


def test_property_over_rule_combinations() -> None:
    """Every subset of size <= 3 of every known id (plus an unknown one), and 2000 seeded random subsets up
    to size 8, under every outcome and mode: heads-up iff Live, CONFIRM_HEADS_UP and only allowlisted ids."""
    ids = sorted(KNOWN_RULE_IDS | {"x.unknown"})
    combos: list[tuple[str, ...]] = [c for n in range(4) for c in itertools.combinations(ids, n)]
    rng = random.Random(44)
    combos += [tuple(rng.sample(ids, rng.randint(1, 8))) for _ in range(2000)]
    combos += [(REVERSIBLE, m) for m in sorted(MUST_RULE_IDS)] + [
        (m, REVERSIBLE) for m in sorted(MUST_RULE_IDS)
    ]
    checked = 0
    for rule_ids in combos:
        for outcome in Outcome:
            for mode in Mode:
                got = tier_for(decision(outcome, rule_ids, mode))
                assert got is expected(outcome, rule_ids, mode), (rule_ids, outcome, mode)
                if set(rule_ids) & MUST_RULE_IDS:
                    assert got is Tier.MUST
                checked += 1
    assert checked > 100_000


@pytest.mark.parametrize("rule", sorted(MUST_RULE_IDS))
def test_every_must_rule_beats_a_heads_up_in_the_real_gate(rule: str) -> None:
    gate = Gate([Fixed(Outcome.CONFIRM_HEADS_UP, REVERSIBLE), Fixed(Outcome.CONFIRM_MUST, rule)])
    d = asyncio.run(gate.decide(ticket_act(), live_ctx()))
    assert d.outcome is Outcome.CONFIRM_MUST and rule in d.rule_ids and REVERSIBLE in d.rule_ids
    assert tier_for(d) is Tier.MUST


def test_default_stages_archive_in_mail_just_runs() -> None:
    # F187 (ADR 0055): no default rule makes a heads-up; a reversible change just runs with a note
    d = asyncio.run(new_gate().decide(act(app=MAIL), ctx(MAIL, e1=TargetInfo("AXButton", "Archive"))))
    assert (d.outcome, d.rule_ids) == (Outcome.ALLOW, ()) and f"note:{REVERSIBLE}" in d.reasons
    assert d.outcome is not HEADS_UP and tier_for(d) is Tier.MUST


@pytest.mark.parametrize(
    ("app", "action", "target"),
    [
        (MAIL, lambda: act(app=MAIL), TargetInfo("AXButton", "Send")),
        (MAIL, lambda: act(app=MAIL), TargetInfo("AXButton", "Move to Trash")),
        (NOTES, lambda: act(app=NOTES), TargetInfo("AXButton", "Delete")),
        (NOTES, lambda: act(Verb.PUT, app=NOTES, text="a\nb"), TargetInfo("AXTextArea", "Body")),
        (TERMINAL, lambda: act(app=TERMINAL), TargetInfo("AXButton", "Archive")),
        (NOTES, lambda: keys("cmd+q", app=NOTES), TargetInfo("AXTextArea", "Body")),
    ],
)  # fmt: skip
def test_default_stages_must_cases_are_never_heads_up(
    app: object, action: object, target: TargetInfo
) -> None:
    c = ctx(app, e1=target)  # type: ignore[arg-type]
    d = asyncio.run(new_gate().decide(action(), c))  # type: ignore[operator]
    assert d.outcome in (Outcome.CONFIRM_MUST, Outcome.DENY) and tier_for(d) is Tier.MUST
