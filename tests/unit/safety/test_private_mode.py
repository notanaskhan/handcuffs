"""F042: the Private mode gate stage (docs/sprints/F042.md, Rev 2). One app only; deny, never confirm."""

import asyncio
import dataclasses
from typing import Any

import pytest

from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId, AgentId
from hc.core.refs import AgentRef, AppRef
from hc.safety.fence_text import FenceTextStage
from hc.safety.focus_change import FocusChangeStage
from hc.safety.gate import Gate, GateContext, Mode, Outcome
from hc.safety.grant_model import GrantModelStage
from hc.safety.hard_deny import APP_TOUCHING, EXEMPT, HardDenyStage
from hc.safety.intent import TargetInfo
from hc.safety.label_stage import LabelStage
from hc.safety.name_floor import NameFloorStage
from hc.safety.policy_stage import PolicyStage
from hc.safety.private_mode import PRIVATE, PrivateModeStage, may_observe_private
from hc.safety.return_model import ReturnModelStage
from hc.safety.risk import RiskStage
from hc.safety.risk_model import RiskModelStage
from hc.safety.scope import ScopeStage
from hc.safety.stages import AlwaysConfirmStage, default_stages
from unit.safety.gate_support import all_on

A = AgentRef(id=AgentId("agt_a"), name="Nova")
NOTES = AppRef(bundle_id="com.apple.Notes", pid=10, name="Notes")
SAFARI = AppRef(bundle_id="com.apple.Safari", pid=11, name="Safari")
UPPER_NOTES = AppRef(bundle_id="COM.APPLE.NOTES", pid=10, name="Notes")
BUTTON = TargetInfo("AXButton", "Open")
ARGS: dict[Verb, dict[str, Any]] = {
    Verb.PUT: {"text": "hi"},
    Verb.KEYS: {"combo": "tab"},
    Verb.LAUNCH: {"app": "Notes"},
    Verb.PICK: {"option": "One"},
    Verb.SCROLL: {"direction": "down"},
}


class Stub:
    def resolve(self, ref: str) -> TargetInfo | None:
        return BUTTON if ref == "e1" else None

    def focused(self) -> TargetInfo | None:
        return BUTTON


def act(verb: Verb, on: AppRef = NOTES, **args: Any) -> Action:
    return Action(id=ActionId.new(), agent=A, app=on, verb=verb, target="e1",
                  args=args or dict(ARGS.get(verb, {})))  # fmt: skip


def ctx(private: str | None = "com.apple.Notes", mode: Mode = Mode.LIVE) -> GateContext:
    claims = ClaimRegistry()
    claims.claim(A, NOTES)
    claims.claim(A, SAFARI)  # Safari is allowed and claimed: only Private mode can deny it
    return GateContext(resolver=Stub(), mode=mode, ui_language="en", allowed_apps=(NOTES, SAFARI),
                       claims=claims, labels=all_on(A), private_app=private)  # fmt: skip


def stage(a: Action, c: GateContext) -> tuple[Outcome, tuple[str, ...], tuple[str, ...]]:
    r = PrivateModeStage()(a, c)
    return r.outcome, r.rule_ids, r.reasons


ALLOW = (Outcome.ALLOW, (), ())
OTHER = (Outcome.DENY, (PRIVATE,), ("other-app",))
UNKNOWN = (Outcome.DENY, (PRIVATE,), ("identity-unknown",))


def test_rule_id_and_name() -> None:
    assert PRIVATE == "deny.private_mode" and PrivateModeStage.name == "private_mode"


@pytest.mark.parametrize("verb", sorted(APP_TOUCHING))
def test_every_app_touching_verb_on_another_app_is_denied(verb: Verb) -> None:
    assert stage(act(verb, SAFARI), ctx()) == OTHER


@pytest.mark.parametrize("verb", sorted(APP_TOUCHING - {Verb.LAUNCH}))
def test_every_app_touching_verb_on_the_private_app_passes_this_stage(verb: Verb) -> None:
    assert stage(act(verb), ctx()) == ALLOW


@pytest.mark.parametrize("verb", sorted(APP_TOUCHING))
def test_no_pid_is_unknown_identity(verb: Verb) -> None:
    assert stage(act(verb, dataclasses.replace(NOTES, pid=None)), ctx()) == UNKNOWN


@pytest.mark.parametrize("verb", sorted(EXEMPT))
def test_exempt_verbs_touch_no_app_and_pass(verb: Verb) -> None:
    assert stage(act(verb, SAFARI, text="x"), ctx()) == ALLOW


@pytest.mark.parametrize("verb", sorted(APP_TOUCHING))
def test_exact_match_only_no_casefolding(verb: Verb) -> None:
    assert stage(act(verb, UPPER_NOTES), ctx()) == OTHER
    assert stage(act(verb), ctx("COM.APPLE.NOTES")) == OTHER


def test_launch_of_the_private_app_with_a_pid_passes() -> None:
    assert stage(act(Verb.LAUNCH, app="Notes"), ctx()) == ALLOW
    assert stage(act(Verb.LAUNCH, app="com.apple.Notes"), ctx()) == ALLOW


def test_launch_of_notes_with_no_pid_is_unknown_identity() -> None:
    assert stage(act(Verb.LAUNCH, dataclasses.replace(NOTES, pid=None), app="Notes"), ctx()) == UNKNOWN


@pytest.mark.parametrize("name", ["Safari", "com.apple.Safari", "Mail", "", "Not an app"])
def test_launch_naming_another_app_is_denied(name: str) -> None:
    # action.app is Notes, but the launch name resolves to something other than the private app
    assert stage(act(Verb.LAUNCH, app=name), ctx()) == OTHER


def test_launch_target_compare_is_exact() -> None:
    # The allowed list holds the upper-case id: the name resolves to it, and it isn't the private app.
    c = dataclasses.replace(ctx(), allowed_apps=(UPPER_NOTES,))
    assert stage(act(Verb.LAUNCH, app="Notes"), c) == OTHER


def test_off_outside_private_mode() -> None:
    for verb in Verb:
        assert stage(act(verb, SAFARI), ctx(None)) == ALLOW


def test_may_observe_private_is_exact() -> None:
    assert may_observe_private(None, "com.apple.Safari")
    assert may_observe_private("com.apple.Notes", "com.apple.Notes")
    assert not may_observe_private("com.apple.Notes", "com.apple.Safari")
    assert not may_observe_private("com.apple.Notes", "COM.APPLE.NOTES")
    assert not may_observe_private("com.apple.Notes", "com.apple.notes")


def test_default_stages_order() -> None:
    kinds = [type(s) for s in default_stages()]
    assert kinds == [HardDenyStage, FenceTextStage, PolicyStage, LabelStage, ScopeStage,  # F063: no pre-undo
                     PrivateModeStage, FocusChangeStage, AlwaysConfirmStage, GrantModelStage,
                     ReturnModelStage, RiskStage,
                     NameFloorStage,
                     RiskModelStage]  # fmt: skip  # F187: the model stage runs last, only after a card


@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("verb", sorted(APP_TOUCHING))
def test_full_gate_denies_never_confirms_or_rehearses(mode: Mode, verb: Verb) -> None:
    d = asyncio.run(Gate(default_stages()).decide(act(verb, SAFARI), ctx(mode=mode)))
    assert d.outcome is Outcome.DENY and d.would is None
    assert PRIVATE in d.rule_ids


def test_full_gate_unchanged_for_the_private_app() -> None:
    d = asyncio.run(Gate(default_stages()).decide(act(Verb.TAP), ctx(mode=Mode.REHEARSAL)))
    assert d.outcome is Outcome.REHEARSE and PRIVATE not in d.rule_ids


@pytest.mark.parametrize("bad", [b"com.apple.Notes", 1, "", "com apple", "x" * 256, "com.apple.Notes\n"])
def test_context_rejects_bad_private_app(bad: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        GateContext(resolver=Stub(), private_app=bad)  # type: ignore[arg-type]


def test_context_default_is_off() -> None:
    assert GateContext(resolver=Stub()).private_app is None
