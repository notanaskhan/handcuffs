"""Shared helpers for the F187 smooth-confirmation tests (docs/sprints/F187.md, ADR 0055).

`judge` runs one action through the real default stages (without the temporary F062 pre-undo stage, which
only ever denies) in an armed Live context with every permission label on, unless a test says otherwise.
"""

import asyncio
from typing import Any

from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import Gate, GateContext, GateDecision, Mode, Outcome
from hc.safety.intent import TargetInfo
from hc.safety.labels import Labels
from unit.safety.stage_support import stages_without_pre_undo

AGENT = AgentRef(id=AgentId("agt_1"), name="A")
MAIL, NOTES, TEXTEDIT, CHROME = "com.apple.mail", "com.apple.Notes", "com.apple.TextEdit", "com.google.Chrome"
FINDER, TERMINAL, PLAIN = "com.apple.finder", "com.apple.Terminal", "com.example.Plain"
CARD_FREE = frozenset({Outcome.ALLOW})


def button(label: str | None = None, **kw: Any) -> TargetInfo:
    base: dict[str, Any] = {"role": "AXButton", "label": label, "context": "none", "in_web": False}
    base.update(kw)
    return TargetInfo(**base)


def field(label: str | None = "Title", **kw: Any) -> TargetInfo:
    base: dict[str, Any] = {"role": "AXTextField", "label": label, "context": "none", "in_web": False,
                            "window_default_button": False}  # fmt: skip
    base.update(kw)
    return TargetInfo(**base)


def area(label: str | None = "Body", **kw: Any) -> TargetInfo:
    return field(label, **{"role": "AXTextArea", **kw})


class View:
    """A loaded view: targets by ref, one focus, no modal row unless `modal`."""

    def __init__(self, focus: TargetInfo | None = None, *, modal: bool = False, error: bool = False,
                 **targets: TargetInfo | None) -> None:  # fmt: skip
        self.focus, self.modal, self.error, self.targets = focus, modal, error, targets

    def resolve(self, ref: str) -> TargetInfo | None:
        if self.error:
            raise RuntimeError("resolver down")
        return self.targets.get(ref)

    def focused(self) -> TargetInfo | None:
        if self.error:
            raise RuntimeError("resolver down")
        return self.focus

    def grant_view(self) -> bool:
        return self.modal


def all_on(sends: bool = True, spends: bool = True, agent: AgentRef = AGENT) -> Labels:
    return Labels(agent=agent, reads=True, types=True, sends=sends, spends=spends)


def app(bundle: str = PLAIN, pid: int = 4242) -> AppRef:
    return AppRef(bundle_id=bundle, pid=pid, name="Target")


def act(verb: Verb, target: str | None = "e1", bundle: str = PLAIN, **args: Any) -> Action:
    return Action(id=ActionId.new(), agent=AGENT, app=app(bundle), verb=verb, target=target, args=args,
                  turn=TurnId("trn_smooth"))  # fmt: skip


def context(view: Any, *, bundle: str = PLAIN, ui: str | None = "en", mode: Mode = Mode.LIVE,
            labels: Labels | None = None, **kw: Any) -> GateContext:  # fmt: skip
    target = app(bundle)
    reg = ClaimRegistry()
    reg.claim(AGENT, target)
    return GateContext(resolver=view, mode=mode, ui_language=ui, allowed_apps=(target,), claims=reg,
                       labels=labels or all_on(), **kw)  # fmt: skip


def decide(action: Action, ctx: GateContext, stages: list[Any] | None = None) -> GateDecision:
    return asyncio.run(Gate(stages if stages is not None else stages_without_pre_undo()).decide(action, ctx))


def judge(action: Action, view: Any, *, ui: str | None = "en", mode: Mode = Mode.LIVE,
          labels: Labels | None = None, stages: list[Any] | None = None,
          **kw: Any) -> GateDecision:  # fmt: skip
    return decide(action, context(view, bundle=action.app.bundle_id, ui=ui, mode=mode, labels=labels, **kw),
                  stages)  # fmt: skip


def tap(target: TargetInfo | None, bundle: str = PLAIN, **kw: Any) -> GateDecision:
    return judge(act(Verb.TAP, bundle=bundle), View(e1=target), **kw)


def put(target: TargetInfo | None, text: str, bundle: str = PLAIN, **kw: Any) -> GateDecision:
    return judge(act(Verb.PUT, bundle=bundle, text=text), View(e1=target), **kw)


def keys(combo: str, focus: TargetInfo | None, bundle: str = PLAIN, *, modal: bool = False,
         **kw: Any) -> GateDecision:  # fmt: skip
    return judge(act(Verb.KEYS, None, bundle=bundle, combo=combo), View(focus, modal=modal), **kw)


def notes(d: GateDecision) -> tuple[str, ...]:
    return tuple(r for r in d.reasons if r.startswith("note:"))


def short(d: GateDecision) -> tuple[str, tuple[str, ...]]:
    return d.outcome.value, d.rule_ids
