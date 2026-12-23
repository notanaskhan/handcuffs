"""F041: scope stage, app claims (docs/sprints/F041.md, rev 2)."""

import asyncio
import dataclasses
from typing import Any

import pytest

from hc.core.action import Action, Verb
from hc.core.claims import ClaimConflict, ClaimRegistry
from hc.core.ids import ActionId, AgentId
from hc.core.refs import AgentRef, AppRef
from hc.safety.fence_text import FenceTextStage
from hc.safety.focus_change import FocusChangeStage
from hc.safety.gate import Gate, GateContext, Mode, Outcome
from hc.safety.grant_model import GrantModelStage
from hc.safety.hard_deny import EXEMPT, HardDenyStage, default_rules
from hc.safety.intent import TargetInfo
from hc.safety.label_stage import LabelStage
from hc.safety.name_floor import NameFloorStage
from hc.safety.policy_stage import PolicyStage
from hc.safety.private_mode import PrivateModeStage
from hc.safety.return_model import ReturnModelStage
from hc.safety.risk import RiskStage
from hc.safety.risk import default_rules as default_risk_rules
from hc.safety.risk_model import RiskModelStage
from hc.safety.scope import CLAIM, UNCLAIMED, ScopeStage
from hc.safety.stages import AlwaysConfirmStage, default_stages
from unit.safety.gate_support import all_on

A = AgentRef(id=AgentId("agt_a"), name="Nova")
B = AgentRef(id=AgentId("agt_b"), name="Kit")
NOTES = AppRef(bundle_id="com.apple.Notes", pid=10, name="Notes")
LOWER_NOTES = AppRef(bundle_id="com.apple.notes", pid=10, name="Notes")
SAFARI = AppRef(bundle_id="com.apple.Safari", pid=11, name="Safari")
BUTTON = TargetInfo("AXButton", "Open", context="none")  # a standard window (F137)
SECRET = TargetInfo("AXSecureTextField", "Password", secure=True)


class Stub:
    def __init__(self, **targets: TargetInfo) -> None:
        self.targets = targets

    def resolve(self, ref: str) -> TargetInfo | None:
        return self.targets.get(ref)

    def focused(self) -> TargetInfo | None:
        return None


def act(
    verb: Verb = Verb.TAP, agent: AgentRef = A, app: AppRef = NOTES, target: str | None = "e1", **args: Any
) -> Action:
    return Action(id=ActionId.new(), agent=agent, app=app, verb=verb, target=target, args=args)


def launch(name: str, agent: AgentRef = A) -> Action:
    return Action(
        id=ActionId.new(), agent=agent, app=NOTES, verb=Verb.LAUNCH, target=None, args={"app": name}
    )


def registry(*held: tuple[AgentRef, AppRef]) -> ClaimRegistry:
    reg = ClaimRegistry()
    for agent, app in held:
        reg.claim(agent, app)
    return reg


def ctx(claims: ClaimRegistry | None, mode: Mode = Mode.LIVE, **targets: TargetInfo) -> GateContext:
    return GateContext(
        resolver=Stub(**(targets or {"e1": BUTTON})),
        mode=mode,
        ui_language="en",
        allowed_apps=(NOTES, SAFARI),
        claims=claims,
    )


def scope(a: Action, c: GateContext) -> tuple[Outcome, tuple[str, ...], tuple[str, ...]]:
    r = ScopeStage()(a, c)
    return r.outcome, r.rule_ids, r.reasons


ALLOW = (Outcome.ALLOW, (), ())
DENY_CLAIM = (Outcome.DENY, (CLAIM,), ("claimed-by-other",))
DENY_UNCLAIMED = (Outcome.DENY, (UNCLAIMED,), ("unclaimed",))


def gate(a: Action, c: GateContext) -> Any:
    """The full gate, with every permission label on for the acting agent (F040): scope is what's tested."""
    return asyncio.run(Gate(default_stages()).decide(a, dataclasses.replace(c, labels=all_on(a.agent))))


# --- the three cases ------------------------------------------------------------------------------------


def test_own_claim_allows_and_full_gate_rehearses_or_allows() -> None:
    reg = registry((A, NOTES))
    assert ScopeStage.name == "scope"
    assert scope(act(), ctx(reg)) == ALLOW
    assert gate(act(), ctx(reg)).outcome is Outcome.ALLOW
    d = gate(act(), ctx(reg, Mode.REHEARSAL))
    assert (d.outcome, d.would) == (Outcome.REHEARSE, Outcome.ALLOW)


def test_app_claimed_by_another_agent_is_denied() -> None:
    reg = registry((B, NOTES))
    assert scope(act(), ctx(reg)) == DENY_CLAIM
    d = gate(act(), ctx(reg, Mode.REHEARSAL))
    assert (d.outcome, d.rule_ids, d.would) == (Outcome.DENY, (CLAIM,), None)


def test_unclaimed_app_is_denied() -> None:
    assert scope(act(), ctx(registry((A, SAFARI)))) == DENY_UNCLAIMED
    assert gate(act(), ctx(registry())).rule_ids == (UNCLAIMED,)


def test_no_registry_fails_closed() -> None:
    assert scope(act(), ctx(None)) == DENY_UNCLAIMED
    assert GateContext(resolver=Stub()).claims is None
    assert gate(act(), ctx(None)).rule_ids == (UNCLAIMED,)


@pytest.mark.parametrize("verb", sorted(EXEMPT))
def test_exempt_verbs_need_no_claim(verb: Verb) -> None:
    a = act(verb, target=None)
    assert scope(a, ctx(None)) == ALLOW
    assert scope(a, ctx(registry((B, NOTES)))) == ALLOW


# --- reading the registry at decide time ----------------------------------------------------------------


def test_claim_released_mid_turn_denies_the_next_action() -> None:
    reg = registry((A, NOTES))
    c = ctx(reg)
    assert gate(act(), c).outcome is Outcome.ALLOW
    reg.release(A, "com.apple.Notes")
    assert gate(act(), c).rule_ids == (UNCLAIMED,)


def test_released_then_claimed_by_another_agent_denies() -> None:
    reg = registry((A, NOTES))
    c = ctx(reg)
    reg.release(A, "com.apple.Notes")
    reg.claim(B, NOTES)
    assert scope(act(), c) == DENY_CLAIM


def test_reclaim_by_same_id_with_new_pid_or_name_still_allows() -> None:
    reg = registry((A, NOTES))
    c = ctx(reg)
    reg.claim(AgentRef(id=A.id, name="Nova renamed"), AppRef(bundle_id="com.apple.Notes", pid=99, name="N"))
    assert scope(act(), c) == ALLOW
    assert scope(act(agent=AgentRef(id=A.id, name="other name")), c) == ALLOW


# --- case-insensitive bundle ids ------------------------------------------------------------------------


def test_mixed_case_bundle_id_resolves_to_the_same_claim() -> None:
    reg = registry((A, NOTES))
    assert scope(act(app=LOWER_NOTES), ctx(reg)) == ALLOW
    with pytest.raises(ClaimConflict):
        reg.claim(B, LOWER_NOTES)
    assert scope(act(agent=B, app=LOWER_NOTES), ctx(reg)) == DENY_CLAIM


# --- two agents, two apps -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("agent", "app", "expected"),
    [(A, NOTES, ALLOW), (A, SAFARI, DENY_CLAIM), (B, SAFARI, ALLOW), (B, NOTES, DENY_CLAIM)],
)
def test_two_agents_two_apps(agent: AgentRef, app: AppRef, expected: Any) -> None:
    reg = registry((A, NOTES), (B, SAFARI))
    assert scope(act(agent=agent, app=app), ctx(reg)) == expected


# --- launch ---------------------------------------------------------------------------------------------


def test_launch_target_held_by_another_agent_is_denied() -> None:
    reg = registry((A, NOTES), (B, SAFARI))
    assert scope(launch("safari"), ctx(reg)) == DENY_CLAIM
    assert gate(launch("safari"), ctx(reg)).rule_ids == (CLAIM,)


@pytest.mark.parametrize("held", [(), ((A, SAFARI),)])
def test_launch_target_unclaimed_or_own_is_allowed(held: tuple[tuple[AgentRef, AppRef], ...]) -> None:
    reg = registry((A, NOTES), *held)
    assert scope(launch("Safari"), ctx(reg)) == ALLOW
    assert gate(launch("Safari"), ctx(reg)).outcome is Outcome.ALLOW


def test_launch_is_checked_against_the_claim_on_the_acting_app() -> None:
    reg = registry((B, NOTES))
    assert scope(launch("Safari"), ctx(reg)) == DENY_CLAIM
    assert scope(launch("Safari"), ctx(registry())) == DENY_UNCLAIMED


# --- order and types ------------------------------------------------------------------------------------


def test_default_stage_order() -> None:
    stages = default_stages()
    order = [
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
        RiskModelStage,  # F187 (ADR 0055 § 5): last, and only after a card
    ]
    assert [type(s) for s in stages] == order
    assert stages[0]._rules is default_rules()
    assert stages[10].rules is default_risk_rules()  # the policy, grant and Return model stages sit before it


def test_hard_deny_rule_comes_before_unclaimed() -> None:
    d = gate(act(Verb.PUT, text="hunter2"), ctx(None, e1=SECRET))
    assert d.outcome is Outcome.DENY
    assert d.rule_ids[:2] == ("deny.secure_field", UNCLAIMED)  # hard-deny first, then scope


class DuckRegistry:
    def holder(self, bundle_id: str) -> AgentRef | None:
        return A


class SubRegistry(ClaimRegistry):
    pass


@pytest.mark.parametrize("bad", ["x", DuckRegistry(), SubRegistry(), {}])
def test_claims_must_be_a_claim_registry(bad: Any) -> None:
    with pytest.raises(TypeError):
        GateContext(resolver=Stub(), claims=bad)


def test_reasons_never_name_the_holder() -> None:
    evil = AgentRef(id=AgentId("agt_evil"), name="claimed_by_other")
    r = ScopeStage()(act(), ctx(registry((evil, NOTES))))
    assert all("evil" not in x for x in r.reasons + r.rule_ids)
    r = ScopeStage()(act(), ctx(registry((B, NOTES))))
    assert all(s not in x for x in r.reasons + r.rule_ids for s in ("Kit", "agt_b"))


def test_unknown_launch_name_is_left_to_hard_deny() -> None:
    reg = registry((A, NOTES))
    assert scope(launch("Calculator"), ctx(reg)) == ALLOW
    assert gate(launch("Calculator"), ctx(reg)).rule_ids == (
        "launch.unknown",
    )  # F192 D3 (was deny.not_allowed)
