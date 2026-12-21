"""Shared helpers for the F040 permission-label tests."""

import asyncio
from typing import Any

from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import AgentId
from hc.core.refs import AgentRef
from hc.safety.gate import Gate, GateContext, GateDecision, Mode, StageResult
from hc.safety.intent import TargetInfo
from hc.safety.label_stage import LabelStage
from hc.safety.labels import Labels
from unit.safety.gate_support import AGENT, APP, Stub, action
from unit.safety.stage_support import stages_without_pre_undo

NAMES = ("reads", "types", "sends", "spends")
OTHER = AgentRef(id=AgentId("agt_2"), name="B")
BUTTON, FIELD, AREA, POPUP = "AXButton", "AXTextField", "AXTextArea", "AXPopUpButton"
FIELD_INFO = TargetInfo(FIELD, "Title")
ALL_ON = Labels(agent=AGENT, reads=True, types=True, sends=True, spends=True)


def off(*names: str, agent: AgentRef = AGENT) -> Labels:
    """Every label on except the ones named."""
    assert set(names) <= set(NAMES), names
    return Labels(agent=agent, **{n: n not in names for n in NAMES})


def gctx(
    labels: Labels | None,
    focus: TargetInfo | None = FIELD_INFO,
    mode: Mode = Mode.LIVE,
    resolver: Any = None,
    **targets: TargetInfo,
) -> GateContext:
    """A context the other stages accept: allowed app, our claim, a non-secure focus, English UI."""
    reg = ClaimRegistry()
    reg.claim(AGENT, APP)
    return GateContext(
        resolver=resolver or Stub(focus, **targets),
        mode=mode,
        ui_language="en",
        allowed_apps=(APP,),
        claims=reg,
        labels=labels,
    )


def gate(a: Action, c: GateContext) -> GateDecision:
    return asyncio.run(Gate(stages_without_pre_undo()).decide(a, c))


def stage(a: Action, c: GateContext) -> StageResult:
    return LabelStage()(a, c)


def keys(combo: str) -> Action:
    return action(Verb.KEYS, target=None, args={"combo": combo})


def put(text: str = "hello", target: str = "e1") -> Action:
    return action(Verb.PUT, target=target, args={"text": text})


def pick(item: str | int) -> Action:
    return action(Verb.PICK, args={"item": item})
