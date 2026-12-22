"""Shared fakes for the F045 risk stage tests (docs/sprints/F045.md, rev 2)."""

import asyncio
from typing import Any

from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import Gate, GateContext, GateDecision, Mode, StageResult
from hc.safety.intent import TargetInfo
from hc.safety.risk import RiskStage, default_rules
from unit.safety.gate_support import all_on
from unit.safety.stage_support import stages_without_pre_undo

A = AgentRef(id=AgentId("agt_a"), name="Nova")
B = AgentRef(id=AgentId("agt_b"), name="Kit")
T1, T2 = TurnId("trn_1"), TurnId("trn_2")
# Bundle ids read from this Mac's Info.plists (macOS 27.2.1); case as shipped.
MAIL = AppRef(bundle_id="com.apple.mail", pid=1, name="Mail")
NOTES = AppRef(bundle_id="com.apple.Notes", pid=2, name="Notes")
TEXTEDIT = AppRef(bundle_id="com.apple.TextEdit", pid=3, name="TextEdit")
TERMINAL = AppRef(bundle_id="com.apple.Terminal", pid=4, name="Terminal")
CALC = AppRef(bundle_id="com.apple.calculator", pid=5, name="Calculator")
HIGH_RISK = ("com.apple.installer", "com.apple.ScriptEditor2", "com.apple.Automator", "com.apple.shortcuts",
             "com.apple.Terminal",
             # F187 (L30, H4): terminals, code editors and IDEs
             "com.googlecode.iterm2", "dev.warp.Warp-Stable", "com.mitchellh.ghostty", "net.kovidgoyal.kitty",
             "com.github.wez.wezterm", "org.alacritty", "com.microsoft.VSCode",
             "com.todesktop.230313mzl4w4u92", "dev.zed.Zed", "com.apple.dt.Xcode",
             # F192 security LOW
             "com.microsoft.VSCodeInsiders", "com.vscodium", "com.jetbrains", "com.sublimetext",
             "com.exafunction.windsurf", "co.zeit.hyper", "org.tabby")  # fmt: skip
# 2026-12-22 security pass HIGH; ADR 0067: their own list (risk.password_manager), always one tap
PASSWORD_MANAGERS = ("com.1password", "com.agilebits", "com.bitwarden", "com.dashlane", "org.keepassxc",
                     "com.lastpass", "me.proton.pass", "in.sinew.Enpass-Desktop")  # fmt: skip
AREA = TargetInfo("AXTextArea", "Body")
BUTTON = TargetInfo("AXButton", "Open", context="none")  # a standard window (F137)


class Stub:
    def __init__(self, focus: TargetInfo | None = AREA, broken: bool = False, **targets: TargetInfo) -> None:
        self.focus, self.broken, self.targets = focus, broken, targets

    def resolve(self, ref: str) -> TargetInfo | None:
        if self.broken:
            raise RuntimeError("resolver down")
        return self.targets.get(ref)

    def focused(self) -> TargetInfo | None:
        if self.broken:
            raise RuntimeError("resolver down")
        return self.focus


def act(
    verb: Verb = Verb.TAP,
    target: str | None = "e1",
    app: AppRef = TEXTEDIT,
    agent: AgentRef = A,
    turn: TurnId | None = T1,
    **args: Any,
) -> Action:
    return Action(id=ActionId.new(), agent=agent, app=app, verb=verb, target=target, args=args, turn=turn)


def keys(combo: str, **kw: Any) -> Action:
    return act(Verb.KEYS, target=None, combo=combo, **kw)


def ctx(
    *apps: AppRef,
    mode: Mode = Mode.LIVE,
    resolver: Any = None,
    agents: tuple[AgentRef, ...] = (A,),
    **targets: TargetInfo,
) -> GateContext:
    """Gate-level context: the apps are allowed and claimed (by the first agent unless several are given)."""
    apps = apps or (TEXTEDIT,)
    reg = ClaimRegistry()
    for i, app in enumerate(apps):
        reg.claim(agents[min(i, len(agents) - 1)], app)
    return GateContext(
        resolver=resolver or Stub(**(targets or {"e1": AREA})),
        mode=mode,
        ui_language="en",
        allowed_apps=tuple(apps),
        claims=reg,
        labels=all_on(agents[0]),
    )


def stage() -> RiskStage:
    return RiskStage(default_rules())


def run(s: RiskStage, a: Action, c: GateContext) -> StageResult:
    return s(a, c)


def decide(gate: Gate, a: Action, c: GateContext) -> GateDecision:
    return asyncio.run(gate.decide(a, c))


def new_gate() -> Gate:
    """One Gate per session: the risk stage's memory lives on it."""
    return Gate(stages_without_pre_undo())
