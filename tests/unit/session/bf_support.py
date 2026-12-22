"""F053 test support: an armed Live `hc run` turn with a fake client that answers bring-forwards.

Offline: the real Session (one Gate, real stages, real tickets), Dispatcher, ActSender and run_once; a
FakeClient (`BfLink`) that answers `observe` from a script of reach codes, `bring_forward` with a scripted
`bring_forward_done`, `bring_back` with a scripted `bring_back_done`, and `act` with `act_result verified`.
Answers are delivered inside `send`, like the act_send Rig (the wait's future already exists).
"""

import asyncio
import copy
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from e2e.support import fixture
from hc.act.journal import UndoJournal
from hc.core.clock import FakeClock
from hc.core.refs import AppRef
from hc.providers.fake import FakeProvider
from hc.safety.tickets import TicketKeys
from hc.session import observe_once as once
from hc.session.act_send import ActSender
from hc.session.run_once import RunSettings, TurnIO, run_turn
from hc.session.session import Session
from hc.session.stop import StopSwitch
from hc.wire.act import ActResultBody, BringBackDoneBody, BringForwardDoneBody
from hc.wire.codec import ActResult, BringBackDone, BringForwardDone, Observation, parse
from hc.wire.outbox import ActOutbox
from unit.session.run_support import Spans, element, lines

NOTES = AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes")
ARM = "msg_testarm00001"
PID = 4242
HOME_CANARY = "com.canary.homeapp"
ROWS = [element("e1", "AXButton", "Open"), element("e7", "AXTextArea", None,
                                                    flags=("enabled", "focused", "editable"))]  # fmt: skip


def body_for(reach: str, gen: int, *, pid: int | None = PID, bundle: str = "com.apple.Notes") -> Any:
    message = copy.deepcopy(fixture("observation" if reach == "ok" else "observation--off-stage"))
    message["agent"] = "agt_cli"
    body = message["body"]
    body.update(reach=reach, gen=gen)
    body["app"].update(pid=pid, bundle_id=bundle)
    body["elements"] = ROWS if reach == "ok" else []
    if reach != "ok":
        body.update(window=None, capability="ax_partial", app_language=None, walk_us=0)
    parsed = parse(json.dumps(message))
    assert isinstance(parsed, Observation)
    return parsed


def done(
    action_id: str, status: str = "ok", *, reason: str | None = None, return_us: int | None = 0,
    reach_us: int | None = 240_000, home: str | None = HOME_CANARY, agent: str = "agt_cli",
) -> Any:  # fmt: skip
    body = BringForwardDoneBody(action_id=action_id, status=status, reason=reason,  # type: ignore[arg-type]
                                home_bundle_id=home, reach_us=reach_us, return_us=return_us)  # fmt: skip
    return BringForwardDone(v=1, id="msg_bfdoneaaaa1", agent=agent, ts_ns=1, type="bring_forward_done",
                            body=body)  # fmt: skip


def back(
    action_id: str, status: str = "restored", *, reason: str | None = None, return_us: int | None = 31_000,
    agent: str = "agt_cli",
) -> Any:  # fmt: skip
    if status != "restored":
        return_us = None
    body = BringBackDoneBody(action_id=action_id, status=status, reason=reason, return_us=return_us)  # type: ignore[arg-type]
    return BringBackDone(v=1, id="msg_bbdoneaaaa1", agent=agent, ts_ns=1, type="bring_back_done", body=body)


Answer = Callable[[Any], Any]  # the request message -> the answer message, or None (never answers)


class BfLink:
    """The fake client. `reaches`: the reach code of each observe in order (the last one repeats)."""

    def __init__(
        self, reaches: Sequence[str], *, bring: Answer | None = None, bring_back: Answer | None = None,
        act_status: str = "verified", pids: Sequence[int | None] | None = None, act_reason: str | None = None,
    ) -> None:  # fmt: skip
        self.sent: list[Any] = []
        self.inbox = once.Inbox(stopped=lambda: False)
        self.lost = asyncio.Event()
        self.reaches, self.pids = list(reaches), list(pids or [PID])
        self.observes = 0
        self.bring = bring if bring is not None else (lambda m: done(m.body.action_id))
        self.bring_back = bring_back if bring_back is not None else (lambda m: back(m.body.action_id))
        self.act_status = act_status
        self.act_reason = act_reason or ("focus_changed" if act_status != "verified" else None)
        self.sender: ActSender | None = None

    async def send(self, message: Any) -> None:
        self.sent.append(message)
        kind = getattr(message, "type", None)
        if kind == "observe":
            if not self.reaches:  # a lost client answers nothing
                return
            i = min(self.observes, len(self.reaches) - 1)
            pid = self.pids[min(self.observes, len(self.pids) - 1)]
            self.observes += 1
            await self.inbox.handle(body_for(self.reaches[i], 41 + self.observes, pid=pid))
        elif kind == "bring_forward" and self.sender is not None:
            answer = self.bring(message)
            if answer is not None:
                self.sender.bring_results.deliver(answer)
        elif kind == "bring_back" and self.sender is not None:
            answer = self.bring_back(message)
            if answer is not None:
                self.sender.bring_results.deliver(answer)
        elif kind == "act" and self.sender is not None:
            timed = self.act_status != "refused"
            result = ActResultBody(action_id=message.body.action_id, status=self.act_status,  # type: ignore[arg-type]
                                   reason=self.act_reason,
                                   ax_error=None, readback=None, act_us=900 if timed else None,
                                   verify_us=None, range=None, via=None)  # fmt: skip
            self.sender.results.deliver(ActResult(v=1, id="msg_actresult01", agent=message.agent, ts_ns=1,
                                                  type="act_result", body=result))  # fmt: skip

    def types(self) -> list[str]:
        return [getattr(m, "type", "?") for m in self.sent]

    def of(self, kind: str) -> list[Any]:
        return [m for m in self.sent if getattr(m, "type", None) == kind]


class Recording(FakeProvider):
    """The scripted provider, keeping every request's prompt and system text (for the privacy checks)."""

    def __init__(self, *args: Any, **kw: Any) -> None:
        super().__init__(*args, **kw)
        self.prompts: list[str] = []

    def stream(self, request: Any) -> Any:
        self.prompts.append(request.system + "\n" + request.prompt)
        return super().stream(request)


@dataclass
class Run:
    code: int
    out: list[str]
    err: list[str]
    link: BfLink
    session: Session
    spans: Spans
    provider: Recording
    events: list[dict[str, Any]] = field(default_factory=list)

    def text(self) -> str:
        return "\n".join(self.out + self.err)

    def humans(self) -> list[str]:
        return [line for line in self.out if not line.startswith("{")]

    def span_rows(self, name: str) -> list[dict[str, Any]]:
        return [r for r in self.spans.rows if r.get("span") == name]


def live_session(*, live: bool = True, ask_first: bool = False, private: bool = False,
                 stop: StopSwitch | None = None, link: BfLink | None = None, overlay: bool = False,
                 clock: FakeClock | None = None) -> tuple[Session, list[str], ActSender]:  # fmt: skip
    printed: list[str] = []
    clock = clock or FakeClock()
    switch = stop or StopSwitch()
    keys = TicketKeys()
    keys.new_session()
    sender = ActSender(send=link.send if link else None, stopped=switch.is_stopped, clock=clock,
                       outbox=ActOutbox(),
                       arm_id=lambda: ARM, emit=printed.append, overlay=overlay,
                       journal=UndoJournal())  # fmt: skip
    session = Session(target=NOTES, self_bundle_ids=frozenset(), emit=printed.append, tickets=keys.issuer(),
                      clock=clock, ui_language="en", stop=switch, live=lambda: live, acts=sender,
                      private=private, ask_before_bring_forward=ask_first)  # fmt: skip
    if link is not None:
        link.sender = sender
    return session, printed, sender


async def run(
    link: BfLink, *script: str, session: Session | None = None, printed: list[str] | None = None,
    confirm: Any = None, spans: Spans | None = None, limit_s: float = 10, provider: Any = None, **kw: Any,
) -> Run:  # fmt: skip
    if session is None:
        session, printed, _ = live_session(link=link, **kw)
    assert printed is not None
    err: list[str] = []
    spans = spans or Spans()
    sender = link.sender
    if sender is not None:
        sender._timing = spans  # the run's timing log (run_cmd passes it at construction)
    provider = provider if provider is not None else Recording(list(lines(*script)))
    settings = RunSettings(loop=False, provider=provider, model="fake-model", reply_grace_s=0.2)
    io = TurnIO(send=link.send, inbox=link.inbox, lost=link.lost, clock=FakeClock(), timing=spans,
                out=printed.append, err=err.append, confirm=confirm)  # fmt: skip
    outcome = await asyncio.wait_for(run_turn(session, "Add bread to the note", io, settings), limit_s)
    if outcome.stderr:
        err.append(outcome.stderr)
    events = [json.loads(line) for line in printed if line.startswith("{")]
    return Run(outcome.code, printed, err, link, session, spans, provider, events)
