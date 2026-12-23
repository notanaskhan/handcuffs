"""Shared fakes for the F137 grant tests (docs/sprints/F137.md, Rev 2)."""

import asyncio
import dataclasses
from typing import Any

from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import Gate, GateContext, GateDecision, Mode, Outcome
from hc.safety.intent import TargetInfo
from hc.safety.labels import Labels
from hc.safety.stages import AlwaysConfirmStage
from unit.safety.stage_support import stages_without_pre_undo

GRANT = "always_confirm.grant"
PERMISSION = "deny.permission_prompt"  # policy 2026-12-23 (docs/policy.md): a permission prompt is denied


def grant_held(outcome: Outcome, rule_ids: tuple[str, ...], reasons: tuple[str, ...]) -> bool:
    """A grant never just runs: a permission prompt is the table's deny, any other grant reading asks."""
    from hc.safety.policy_facts import permission

    if permission(reasons):
        return outcome is Outcome.DENY and PERMISSION in rule_ids
    return outcome is Outcome.CONFIRM_MUST and GRANT in rule_ids


AGENT = AgentRef(id=AgentId("agt_1"), name="Ada")
APP = AppRef(bundle_id="com.apple.Safari", pid=1, name="Safari")
MODAL = ("sheet", "dialog", "popover")


def button(label: str | None, context: str | None = "none", role: str | None = "AXButton",
           near: str | None = None) -> TargetInfo:  # fmt: skip
    return TargetInfo(role=role, label=label, near=near, context=context)


class Resolver:
    """resolve / focused / grant_view, as ShownResolver answers them."""

    def __init__(self, focus: TargetInfo | None = None, view: bool = False, **targets: TargetInfo) -> None:
        self.focus, self.view, self.targets = focus, view, targets

    def resolve(self, ref: str) -> TargetInfo | None:
        return self.targets.get(ref)

    def focused(self) -> TargetInfo | None:
        return self.focus

    def grant_view(self) -> bool:
        return self.view


def act(verb: Verb = Verb.TAP, target: str | None = "e1", **args: Any) -> Action:
    return Action(id=ActionId.new(), agent=AGENT, app=APP, verb=verb, target=target, args=args,
                  turn=TurnId("trn_1"), line_no=1)  # fmt: skip


def tap(ref: str = "e1") -> Action:
    return act(Verb.TAP, ref)


def pick(item: str, ref: str = "e1") -> Action:
    return act(Verb.PICK, ref, item=item)


def keys(combo: str) -> Action:
    return act(Verb.KEYS, None, combo=combo)


def put(text: str, ref: str = "e1") -> Action:
    return act(Verb.PUT, ref, text=text, at="end")


def labels(reads: bool = True, types: bool = True, sends: bool = True, spends: bool = True) -> Labels:
    return Labels(agent=AGENT, reads=reads, types=types, sends=sends, spends=spends)


def held() -> ClaimRegistry:
    claims = ClaimRegistry()
    claims.claim(AGENT, APP)
    return claims


def ctx(
    resolver: Any, mode: Mode = Mode.LIVE, lang: str | None = "en", lab: Labels | None = None
) -> GateContext:
    return GateContext(resolver=resolver, mode=mode, ui_language=lang, allowed_apps=(APP,), claims=held(),
                       labels=lab if lab is not None else labels())  # fmt: skip


def stage(a: Action, resolver: Any, lang: str = "en") -> tuple[Outcome, tuple[str, ...], tuple[str, ...]]:
    r = AlwaysConfirmStage()(a, ctx(resolver, lang=lang))
    return r.outcome, r.rule_ids, r.reasons


def gate(a: Action, resolver: Any, **kw: Any) -> GateDecision:
    return asyncio.run(Gate(stages_without_pre_undo()).decide(a, ctx(resolver, **kw)))


def outcome(d: GateDecision) -> Outcome:
    return d.would if d.outcome is Outcome.REHEARSE and d.would is not None else d.outcome


def with_labels(c: GateContext, lab: Labels) -> GateContext:
    return dataclasses.replace(c, labels=lab)
