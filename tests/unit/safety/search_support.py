"""Shared helpers for the F186 search-Return tests (docs/sprints/F186.md § 3).

The SYNTHETIC_* pins are test data only, never shipped (contract D8): batch B's read-only probe records the
real address-bar facts as fixtures, and those replace them.
"""

import asyncio
from typing import Any

from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import Gate, GateContext, GateDecision, Mode
from hc.safety.intent import TargetInfo
from hc.safety.labels import Labels
from hc.safety.omnibox_pins import OmniboxPin
from unit.safety.stage_support import stages_without_pre_undo

AGENT = AgentRef(id=AgentId("agt_1"), name="A")
NOTES = "com.example.Notes"
CHROME, SAFARI, FIXTURE = "com.google.Chrome", "com.apple.Safari", "dev.hcfixture.FixtureApp"
CHROME_LABEL, SAFARI_LABEL = "Address and search bar", "Smart Search Field"
SYNTHETIC_CHROME = OmniboxPin(bundle_id=CHROME, role="AXTextField", subrole=None, label=CHROME_LABEL,
                              browser_version="synthetic", macos_version="synthetic", probed="synthetic",
                              fixture="")  # fmt: skip
SYNTHETIC_SAFARI = OmniboxPin(bundle_id=SAFARI, role="AXTextField", subrole=None, label=SAFARI_LABEL,
                              browser_version="synthetic", macos_version="synthetic", probed="synthetic",
                              fixture="")  # fmt: skip
SYNTHETIC_PINS = (SYNTHETIC_CHROME, SYNTHETIC_SAFARI)

# Today's outcomes for a Return judged as a send (computed on main 3dfda0f, pinned as literals).
SEND_OFF = ("deny", ("label.sends", "always_confirm.send"))
SEND_ON = ("confirm_must", ("always_confirm.send",))
SEND_SPENDS_OFF = ("deny", ("label.unknown", "always_confirm.send"))


def search(**kw: Any) -> TargetInfo:
    """A native NSSearchField-like focus: AXTextField / AXSearchField, outside any web area, no modal, in a
    window with no default button (Rev 3)."""
    base: dict[str, Any] = {"role": "AXTextField", "label": "Search", "context": "none",
                            "subrole": "AXSearchField", "in_web": False,
                            "window_default_button": False}  # fmt: skip
    base.update(kw)
    return TargetInfo(**base)


def omnibox(bundle: str = CHROME, **kw: Any) -> TargetInfo:
    label = CHROME_LABEL if bundle == CHROME else SAFARI_LABEL
    base: dict[str, Any] = {"role": "AXTextField", "label": label, "context": "none", "subrole": None,
                            "in_web": False, "value": "lo-fi music",
                            "window_default_button": False}  # fmt: skip
    base.update(kw)
    return TargetInfo(**base)


class View:
    """A loaded view: one focus, no modal or consent row unless `modal`."""

    def __init__(self, focus: TargetInfo | None, *, modal: bool = False, error: bool = False) -> None:
        self.focus, self.modal, self.error = focus, modal, error
        self.calls = 0

    def resolve(self, ref: str) -> TargetInfo | None:
        return None

    def focused(self) -> TargetInfo | None:
        self.calls += 1
        if self.error:
            raise RuntimeError("resolver down")
        return self.focus

    def grant_view(self) -> bool:
        return self.modal


def labels(sends: bool = False, spends: bool = False, agent: AgentRef = AGENT) -> Labels:
    return Labels(agent=agent, reads=True, types=True, sends=sends, spends=spends)


def app(bundle: str = NOTES) -> AppRef:
    return AppRef(bundle_id=bundle, pid=1, name="Target")


def keys(combo: str = "return", bundle: str = NOTES) -> Action:
    return Action(id=ActionId.new(), agent=AGENT, app=app(bundle), verb=Verb.KEYS, target=None,
                  args={"combo": combo}, turn=TurnId("trn_search"))  # fmt: skip


def context(view: Any, *, bundle: str = NOTES, sends: bool = False, spends: bool = False,
            ui: str | None = "en", mode: Mode = Mode.LIVE,
            private: str | None = None) -> GateContext:  # fmt: skip
    target = app(bundle)
    reg = ClaimRegistry()
    reg.claim(AGENT, target)
    return GateContext(resolver=view, mode=mode, ui_language=ui, allowed_apps=(target,), claims=reg,
                       labels=labels(sends, spends), private_app=private)  # fmt: skip


def decide(action: Action, ctx: GateContext, stages: list[Any] | None = None) -> GateDecision:
    return asyncio.run(Gate(stages if stages is not None else stages_without_pre_undo()).decide(action, ctx))


def judge(focus: TargetInfo | None, combo: str = "return", *, bundle: str = NOTES, sends: bool = False,
          spends: bool = False, ui: str | None = "en", modal: bool = False) -> GateDecision:  # fmt: skip
    view = View(focus, modal=modal)
    return decide(keys(combo, bundle), context(view, bundle=bundle, sends=sends, spends=spends, ui=ui))


def short(d: GateDecision) -> tuple[str, tuple[str, ...]]:
    return d.outcome.value, d.rule_ids
