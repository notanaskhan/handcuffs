"""F193 rig: an armed Live (or Rehearsal) `hc run` session whose fake client answers each observe as the app
the observe names, with a task catalog (F191/F192 fakes) and a claim registry that records every call.
Offline: StepLink (unit.session.step_support), FakeClock, the session's real Gate, Dispatcher and tickets."""

from typing import Any

from hc.core.claims import ClaimRegistry
from hc.core.refs import AgentRef, AppRef
from hc.wire.observe import ObservationBody
from unit.session.bf_support import done
from unit.session.launch_session_support import NOTES_APP, entry, listed
from unit.session.run_support import element
from unit.session.step_support import LiveRun, StepLink, Turns, live_rig, play

CHROME = entry("com.google.Chrome", "Google Chrome", 612)
TEXTEDIT = entry("com.apple.TextEdit", "TextEdit", 610)
SAFARI = entry("com.apple.Safari", "Safari")  # installed, not running: a cold launch
ROWS = [element("e3", "AXTextField", "Search", flags=("enabled", "editable")),
        element("e8", "AXButton", "Bold")]  # fmt: skip


class SpyClaims:
    """Stands in for `session.claims` (the gate keeps the same real ClaimRegistry in its context: it takes no
    subclass): records claim / release / release_agent in order as (verb, agent id, bundle id)."""

    def __init__(self, registry: ClaimRegistry) -> None:
        self.registry = registry
        self.calls: list[tuple[str, str, str]] = []

    def claim(self, agent: AgentRef, app: AppRef) -> None:
        self.calls.append(("claim", str(agent.id), app.bundle_id))
        self.registry.claim(agent, app)

    def release(self, agent: AgentRef, bundle_id: str) -> bool:
        self.calls.append(("release", str(agent.id), bundle_id.casefold()))
        return self.registry.release(agent, bundle_id)

    def release_agent(self, agent: AgentRef) -> list[str]:
        self.calls.append(("release_agent", str(agent.id), ""))
        return self.registry.release_agent(agent)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.registry, name)


class AppLink(StepLink):
    """Answers each observe as the app it names (pid and name from `apps`); `reach[bundle]` scripts the reach
    of that app's next observes (popped one per observe; empty: ok)."""

    def __init__(self, *a: Any, apps: dict[str, tuple[int, str]], **kw: Any) -> None:
        super().__init__(*a, **kw)
        self.apps = apps
        self.reach: dict[str, list[str]] = {}
        self.asked: list[str] = []
        # reach-any: the client's bring_forward answer (status, reason); None never answers. `brought` is the
        # app each bring_forward named, in order.
        self.bring: tuple[str, str | None] | None = ("timeout", None)
        self.brought: list[str] = []

    async def send(self, message: Any) -> None:
        kind = getattr(message, "type", None)
        if kind == "observe":
            self.asked.append(message.body.app.bundle_id)
        if kind == "bring_forward":
            self.brought.append(message.body.app.bundle_id)
            if self.bring is not None and self.sender is not None:
                status, reason = self.bring
                self.sender.bring_results.deliver(done(message.body.action_id, status, reason=reason))
            return
        await super().send(message)

    def body(self, index: int) -> ObservationBody | None:
        got = super().body(index)
        if got is None or not self.asked:
            return got
        bundle = self.asked[-1]
        pid, name = self.apps.get(bundle, (4242, "Notes"))
        app = got.app.model_copy(update={"bundle_id": bundle, "pid": pid, "name": name})
        got = got.model_copy(update={"app": app})
        script = self.reach.get(bundle)
        if script:
            code = script.pop(0)
            got = got.model_copy(update={"reach": code, "elements": [], "window": None})
        return got


APPS = {"com.apple.Notes": (4242, "Notes"), "com.google.Chrome": (612, "Google Chrome"),
        "com.apple.TextEdit": (610, "TextEdit"), "com.apple.Safari": (733, "Safari")}  # fmt: skip


async def rig(*entries: dict[str, Any], live: bool = True, results: Any = (), private: bool = False,
              apps: dict[str, tuple[int, str]] | None = None) -> tuple[LiveRun, SpyClaims]:  # fmt: skip
    run = live_rig(rows=ROWS, live=live, results=results, private=private)
    link = AppLink(run.link.reply, results=results, apps=apps or APPS)
    link.sender = run.link.sender
    run.link = link
    assert run.session.acts is not None
    run.session.acts.bind(link.send)
    spy = await listed(*(entries or (CHROME, TEXTEDIT, SAFARI, NOTES_APP)))
    spy.install(run.session)
    claims = SpyClaims(run.session.claims)
    run.session.claims = claims  # type: ignore[assignment]
    return run, claims


async def go(run: LiveRun, *turns: list[str]) -> Any:
    """The run with the planner answering turn k with turns[k], then an empty turn (the task is done)."""
    return await play(run, Turns(*turns, []))


def note_of(request: Any) -> str:
    return str(request.prompt)
