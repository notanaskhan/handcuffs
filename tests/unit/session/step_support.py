"""F050/F051 rig: an armed Live `hc run` session with a real ActSender, a fake client that answers observes
and acts by script, and a planner that can answer several turns (re-plans).

Offline: FakeLink-style link (no socket), FakeClock, the session's real Gate, Dispatcher and ticket issuer.
The link answers observe number `i` (0 = the turn's own) with the turn's observation at gen 41 + i, passed
through `change(i, body)` (None: no answer). It answers act number `j` with `results[j]` (status, reason);
past the end of `results` every act is `verified`; `NO_REPLY` sends nothing (the sender's wait times out).
"""

import asyncio
import json
from collections.abc import AsyncGenerator, Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from hc.act.journal import UndoJournal
from hc.core.clock import FakeClock
from hc.core.refs import AppRef
from hc.providers.base import ProviderRequest
from hc.providers.fake import FakeProvider, Step
from hc.safety.tickets import TicketKeys
from hc.session import observe_once as once
from hc.session.act_send import ActSender
from hc.session.session import CLI_RUN_PROFILE, Session
from hc.session.stop import StopSwitch
from hc.wire.act import ActResultBody
from hc.wire.codec import Act, ActResult, Observation
from hc.wire.observe import ObservationBody
from hc.wire.outbox import ActOutbox
from unit.session.run_support import NOTES, Spans, Turn, element, lines, observation, turn

ARM = "msg_testarm00001"
NO_REPLY = ("no_reply", None)
SENDS_ON = replace(CLI_RUN_PROFILE, sends=True)
ROWS = [
    element("e5", "AXButton", "Send"),  # always_confirm.send: confirm_must
    element("e8", "AXButton", "Bold"),
    element("e9", "AXButton", "Italic"),
    element("e12", "AXButton", "Underline"),
]
Change = Callable[[int, ObservationBody], ObservationBody | None]


def without(ref: str) -> Callable[[ObservationBody], ObservationBody]:
    """The same screen without `ref`'s row (its fingerprint is gone)."""

    def change(body: ObservationBody) -> ObservationBody:
        return body.model_copy(update={"elements": [e for e in body.elements if e.ref != ref]})

    return change


def unreachable(code: str) -> Callable[[ObservationBody], ObservationBody]:
    def change(body: ObservationBody) -> ObservationBody:
        app = body.app.model_copy(update={"pid": None}) if code == "not_running" else body.app
        return body.model_copy(update={"reach": code, "elements": [], "app": app, "window": None,
                                       "app_language": None})  # fmt: skip

    return change


def at(index: int, change: Callable[[ObservationBody], ObservationBody | None]) -> Change:
    """Apply `change` to observe number `index` only."""
    return lambda i, body: change(body) if i == index else body


class StepLink:
    """The fake client: records every message; answers observes and acts by script."""

    def __init__(self, reply: Observation, *, change: Change | None = None,
                 results: Sequence[tuple[str, str | None]] = ()) -> None:  # fmt: skip
        self.sent: list[Any] = []
        self.inbox = once.Inbox(stopped=lambda: False)
        self.lost = asyncio.Event()
        self.reply = reply
        self.change = change
        self.results = list(results)
        self.observes = 0
        self.acts = 0
        self.sender: ActSender | None = None
        self.before_reply: dict[int, list[Observation]] = {}  # observe index -> observations queued first
        self.after_act: dict[int, Callable[[], None]] = {}  # act index -> hook after its result
        self.readback: str | None = None  # F061: what every act_result's `readback` carries (screen text)
        self.act_us: dict[int, int | None] = {}  # F061: act index -> its act_us (default: 1200, refused None)

    def body(self, index: int) -> ObservationBody | None:
        body = self.reply.body.model_copy(update={"gen": self.reply.body.gen + index})
        return body if self.change is None else self.change(index, body)

    async def send(self, message: Any) -> None:
        self.sent.append(message)
        kind = getattr(message, "type", None)
        if kind == "observe":
            index = self.observes
            self.observes += 1
            for early in self.before_reply.get(index, []):
                await self.inbox.handle(early)
            body = self.body(index)
            if body is not None:
                await self.inbox.handle(self.reply.model_copy(update={"body": body}))
        elif kind == "act":
            assert self.sender is not None and self.sender.outbox.take(message), "only an outbox act, once"
            index = self.acts
            self.acts += 1
            status, reason = self.results[index] if index < len(self.results) else ("verified", None)
            if (status, reason) != NO_REPLY:
                timed = self.act_us.get(index, 1200 if status != "refused" else None)
                self.sender.results.deliver(result(message, status, reason, readback=self.readback,
                                                   act_us=timed))  # fmt: skip
            hook = self.after_act.get(index)
            if hook is not None:
                hook()

    def types(self) -> list[str]:
        return [getattr(m, "type", "?") for m in self.sent]

    def observe_messages(self) -> list[Any]:
        return [m for m in self.sent if getattr(m, "type", None) == "observe"]

    def act_messages(self) -> list[Act]:
        return [m for m in self.sent if getattr(m, "type", None) == "act"]


def result(a: Act, status: str, reason: str | None, *, readback: str | None = None,
           act_us: int | str | None = "default") -> ActResult:  # fmt: skip
    timed = (1200 if status != "refused" else None) if act_us == "default" else act_us
    body = ActResultBody(action_id=a.body.action_id, status=status, reason=reason, ax_error=None,  # type: ignore[arg-type]
                         readback=readback, act_us=timed, verify_us=None, range=None, via=None)  # fmt: skip
    return ActResult(v=1, id="msg_resultaaaa1", agent=a.agent, ts_ns=1, type="act_result", body=body)


class Turns:
    """A planner that answers request k with scripts[k] (the last one again past the end)."""

    name = "fake"
    url_hash = None

    def __init__(self, *scripts: Sequence[str]) -> None:
        self.scripts = [lines(*s) for s in scripts]
        self.requests: list[ProviderRequest] = []

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Any]:
        self.requests.append(request)
        script: Sequence[Step] = self.scripts[min(len(self.requests), len(self.scripts)) - 1]
        async for chunk in FakeProvider(list(script)).stream(request):
            yield chunk


@dataclass
class LiveRun:
    session: Session
    link: StepLink
    spans: Spans
    printed: list[str]
    keys: TicketKeys
    minted: list[Any] = field(default_factory=list)

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.printed if line.startswith("{")]

    def denied_rules(self) -> list[str]:
        return [r["rule_ids"][0] for r in self.records() if r.get("event") == "denied"]


def live_rig(*, change: Change | None = None, results: Sequence[tuple[str, str | None]] = (),
             rows: list[dict[str, Any]] | None = None, private: bool = False, live: bool = True,
             act_timeout_s: float = 1.0, decisions: Any = None, target: AppRef = NOTES,
             reply: Observation | None = None) -> LiveRun:  # fmt: skip
    printed: list[str] = []
    spans = Spans()
    keys = TicketKeys()
    keys.new_session()
    switch = StopSwitch()
    link = StepLink(reply or observation(elements=rows or ROWS), change=change, results=results)
    clock = FakeClock()
    sender = ActSender(send=link.send, stopped=switch.is_stopped, clock=clock, outbox=ActOutbox(),
                       arm_id=lambda: ARM, emit=printed.append, timing=spans,
                       timeout_s=act_timeout_s, journal=UndoJournal())  # fmt: skip
    link.sender = sender
    session = Session(target=target, self_bundle_ids=frozenset(), emit=printed.append, tickets=keys.issuer(),
                      clock=clock, ui_language="en", stop=switch, private=private, timing=spans,
                      live=(lambda: True) if live else (lambda: False), acts=sender,
                      decisions=decisions)  # fmt: skip
    session.ctx = replace(session.ctx, labels=SENDS_ON)
    session.printed = printed  # type: ignore[attr-defined]
    return LiveRun(session, link, spans, printed, keys)


async def play(run: LiveRun, script: Any, *, floor: Any = None, grace: float = 0.2, **loop: Any) -> Turn:
    """One `hc run` turn (with its re-plans) on the rig; `script` is a Turns or a list of lines (F067: a
    re-plan after a list then gets an empty turn)."""
    planner = script if hasattr(script, "stream") else Turns(script, [])
    return await turn(planner, session=run.session, link=run.link, spans=run.spans,  # type: ignore[arg-type]
                      floor=floor, grace=grace, **loop)  # fmt: skip
