"""F192 session fakes: a real TaskApps on a FakeWire (unit.session.apps_support) with its first `listed`
answer
already in, spied `current` / `refresh` counts, and launch actions of the session's own agent. Offline."""

from dataclasses import dataclass
from typing import Any

from hc.core.action import Action, Verb
from hc.core.ids import ActionId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.session.session import RUN_AGENT, Session
from unit.session.apps_support import NOTES, Rig, answer, ids, rig
from unit.session.run_support import lines, new_session, turn

NOTES_PID = AppRef(bundle_id="com.apple.Notes", pid=4242, name="Notes")  # the observation fixture's pid


def entry(bundle_id: str, name: str | None, *pids: int) -> dict[str, Any]:
    return {"bundle_id": bundle_id, "name": name, "pids": list(pids), "installed": True}


CHROME = entry("com.google.Chrome", "Google Chrome", 612)
CANARY = entry("com.google.Chrome.canary", "Google Chrome")
TERMINAL = entry("com.apple.Terminal", "Terminal")
PASSWORDS = entry("com.apple.Passwords", "Passwords")
NOTES_APP = entry("com.apple.Notes", "Notes", 4242)


@dataclass
class Spy:
    """Stands in for the session's TaskApps: counts the session's own calls and forwards each to the real one
    (`rig.apps`), so internal calls (refresh waits through current) are not counted twice."""

    rig: Rig
    current_calls: int = 0
    refresh_calls: int = 0

    @property
    def current(self) -> int:
        return self.current_calls

    @property
    def refresh(self) -> int:
        return self.refresh_calls

    def install(self, session: Session) -> None:
        session.apps = _Calls(self)  # type: ignore[assignment]

    def writes(self) -> int:
        return len(self.rig.wire.sent)


class _Calls:
    """The TaskApps face the session sees (current / refresh / start), counted on the Spy."""

    def __init__(self, spy: Spy) -> None:
        self.spy = spy

    async def start(self) -> None:
        await self.spy.rig.apps.start()

    async def current(self) -> Any:
        self.spy.current_calls += 1
        return await self.spy.rig.apps.current()

    async def refresh(self) -> Any:
        self.spy.refresh_calls += 1
        return await self.spy.rig.apps.refresh()


async def listed(*entries: dict[str, Any], refreshed: tuple[dict[str, Any], ...] | None = None,
                 private: bool = False) -> Spy:  # fmt: skip
    """A started TaskApps whose first answer lists `entries`; a refresh is answered with `refreshed` (None:
    never answered, so it times out and keeps the first snapshot)."""
    r = rig(private=private, target=NOTES)
    await r.apps.start()
    if r.wire.sent:
        r.apps.deliver(answer(ids(r)[0], *entries))
    if refreshed is not None:
        real_request = r.apps._request

        async def request() -> None:
            await real_request()
            if len(ids(r)) == 2:
                r.sleep.at(5, lambda: r.apps.deliver(answer(ids(r)[1], *refreshed)))

        r.apps._request = request  # type: ignore[method-assign]
    return Spy(r)


def session_with(spy: Spy, printed: list[str] | None = None, **kw: Any) -> Session:
    session = new_session(printed if printed is not None else [], **kw)
    spy.install(session)
    return session


def launch(name: str, *, agent: AgentRef = RUN_AGENT, app: AppRef = NOTES_PID, line_no: int = 1) -> Action:
    return Action(id=ActionId.new(), agent=agent, app=app, verb=Verb.LAUNCH, target=None, args={"app": name},
                  turn=TurnId("trn_t"), line_no=line_no)  # fmt: skip


async def run(session: Session, *script: str, one_chunk: bool = True, **kw: Any) -> Any:
    """One `hc run` turn; `one_chunk`: the planner's whole answer in one chunk (every line queued at once)."""
    from hc.providers.fake import Text

    planner = [Text("".join(s + "\n" for s in script))] if one_chunk else lines(*script)
    return await turn(planner, session=session, **kw)
