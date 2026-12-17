"""Shared fakes for the F017 gate tests."""

import asyncio
from pathlib import Path
from typing import Any

from hc.core.action import Action, Verb
from hc.core.ids import ActionId, AgentId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import Gate, GateContext, Mode, Outcome, StageResult
from hc.safety.intent import TargetInfo
from hc.safety.labels import Labels
from hc.safety.stages import AlwaysConfirmStage

ROOT = Path(__file__).parents[3]
AGENT = AgentRef(id=AgentId("agt_1"), name="A")
APP = AppRef(bundle_id="com.apple.Mail", pid=1, name="Mail")
OC = Outcome


def all_on(agent: AgentRef = AGENT) -> Labels:
    """Every permission label on (F040): for tests about other stages that expect a non-deny outcome."""
    return Labels(agent=agent, reads=True, types=True, sends=True, spends=True)


class Stub:
    def __init__(self, focus: TargetInfo | None = None, **targets: TargetInfo) -> None:
        self.targets, self.focus = targets, focus

    def resolve(self, ref: str) -> TargetInfo | None:
        return self.targets.get(ref)

    def focused(self) -> TargetInfo | None:
        return self.focus


def action(verb: Verb = Verb.TAP, target: str | None = "e1", **kw: Any) -> Action:
    return Action(id=ActionId.new(), agent=AGENT, app=APP, verb=verb, target=target, **kw)


def ctx(
    mode: Mode = Mode.LIVE, lang: str | None = "en", focus: TargetInfo | None = None, **targets: TargetInfo
) -> GateContext:
    return GateContext(resolver=Stub(focus, **targets), mode=mode, ui_language=lang)


class Fixed:
    def __init__(self, outcome: Outcome, *rule_ids: str, name: str = "fixed", log: list[str] | None = None):
        self.result, self.name, self.log = StageResult(outcome, rule_ids), name, log

    def __call__(self, a: Action, c: GateContext) -> StageResult:
        if self.log is not None:
            self.log.append(self.name)
        return self.result


def decide(stages: list[Any], c: GateContext | None = None, a: Action | None = None) -> Any:
    return asyncio.run(Gate(stages).decide(a or action(), c or ctx()))


class Boom:
    name = "boom"

    def __init__(self, exc: BaseException) -> None:
        self.exc = exc

    def __call__(self, a: Action, c: GateContext) -> StageResult:
        raise self.exc


def run_stage(a: Action, c: GateContext) -> Any:
    return asyncio.run(Gate([AlwaysConfirmStage()]).decide(a, c))
