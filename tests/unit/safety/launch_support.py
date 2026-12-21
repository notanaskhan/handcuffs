"""F192 fixtures (docs/sprints/F192.md § 3): the fake catalog FAKE, built through `AppCatalog.from_result`
on a fake `listed` body, gate contexts on it, and launch actions. Offline; nothing real is listed or
opened."""

import asyncio
import dataclasses
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from hc.core.action import Action, Verb
from hc.core.catalog import AppCatalog
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import Gate, GateContext, GateDecision, Mode
from hc.safety.labels import Labels
from hc.safety.stages import default_stages
from hc.session.session import CLI_RUN_PROFILE, CLIENT_BUNDLE_ID

CLI = AgentRef(id=AgentId("agt_cli"), name="cli")
FIXTURE = AppRef(bundle_id="dev.hcfixture.FixtureApp", pid=42, name="FixtureApp")
CHROME, BETA, SAFARI = "com.google.Chrome", "com.google.Chrome.beta", "com.apple.Safari"
TERMINAL, XCODE = "com.apple.Terminal", "com.apple.dt.Xcode"


@dataclass(frozen=True)
class Entry:
    bundle_id: str
    name: str | None
    pids: tuple[int, ...] = ()
    installed: bool = True


@dataclass(frozen=True)
class Listed:
    apps: tuple[Entry, ...]
    truncated: bool = False
    status: str = "listed"


ROWS = (
    Entry(CHROME, "Google Chrome", (501,)),
    Entry(BETA, "Google Chrome Beta"),
    Entry(SAFARI, "Safari"),
    Entry("com.apple.TextEdit", "TextEdit"),
    Entry(FIXTURE.bundle_id, "FixtureApp", (42,)),
    Entry(TERMINAL, "Terminal"),
    Entry("com.apple.systempreferences", "System Settings"),
    Entry("com.apple.Passwords", "Passwords"),
    Entry("com.apple.keychainaccess", "Keychain Access"),
    Entry("com.googlecode.iterm2", "iTerm"),
    Entry("com.apple.ScriptEditor2", "Script Editor"),
    Entry("com.microsoft.VSCode", "Visual Studio Code"),
    Entry(XCODE, "Xcode"),
)


def catalog(*rows: Entry, truncated: bool = False) -> AppCatalog:
    return AppCatalog.from_result(Listed(tuple(rows), truncated))


FAKE = catalog(*ROWS)
FAKE_TRUNCATED = catalog(*ROWS, truncated=True)
ALL_ON = Labels(agent=CLI, reads=True, types=True, sends=True, spends=True)
ALL_OFF = Labels(agent=CLI, reads=False, types=False, sends=False, spends=False)
PROFILES = {"built-in": dataclasses.replace(CLI_RUN_PROFILE, agent=CLI), "all-on": ALL_ON, "all-off": ALL_OFF}
MODES = (Mode.REHEARSAL, Mode.LIVE)


class NoTargets:
    def resolve(self, ref: str) -> None:
        return None

    def focused(self) -> None:
        return None


def launch(name: object, *, agent: AgentRef = CLI, app: AppRef = FIXTURE) -> Action:
    return Action(id=ActionId.new(), agent=agent, app=app, verb=Verb.LAUNCH, target=None,
                  args={"app": name}, turn=TurnId("trn_t"), line_no=1)  # type: ignore[dict-item]  # fmt: skip


def claims(agent: AgentRef = CLI, *held: tuple[AgentRef, str]) -> ClaimRegistry:
    registry = ClaimRegistry()
    registry.claim(agent, FIXTURE)
    for who, bundle in held:
        registry.claim(who, AppRef(bundle_id=bundle, pid=None, name="held"))
    return registry


def ctx(cat: AppCatalog | None = FAKE, *, mode: Mode = Mode.LIVE, labels: Labels | None = None,
        registry: ClaimRegistry | None = None, **kw: Any) -> GateContext:  # fmt: skip
    kw.setdefault("self_bundle_ids", frozenset({CLIENT_BUNDLE_ID}))
    kw.setdefault("resolver", NoTargets())
    return GateContext(mode=mode, allowed_apps=(FIXTURE,), catalog=cat,
                       claims=registry or claims(), labels=labels or ALL_ON, ui_language="en",
                       **kw)  # fmt: skip


def decide(action: Action, context: GateContext) -> GateDecision:
    return asyncio.run(Gate(default_stages()).decide(action, context))


def level(decision: GateDecision) -> str:
    """The outcome Live would have (Rehearsal's `would`), as a string."""
    return str(decision.would if decision.would is not None else decision.outcome)


def kinds(names: Sequence[str]) -> list[str]:
    from hc.safety.hard_deny import launch_resolution

    return [str(launch_resolution(launch(n), ctx()).kind) for n in names]
