"""Fakes for the F030 run tests: a fake client link (send + inbox), a span recorder, sessions and turns.

Offline: no socket, no client, no model. The link answers every observe with an observation built from the
protocol fixtures; the provider is the scripted FakeProvider.
"""

import asyncio
import copy
import dataclasses
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from e2e.support import fixture
from hc.core.action import Action, Verb
from hc.core.clock import FakeClock
from hc.core.ids import ActionId, TurnId
from hc.core.refs import AppRef
from hc.providers.fake import FakeProvider, Step, Text
from hc.session import observe_once as once
from hc.session.run_once import RunSettings, TurnIO, run_turn
from hc.session.session import RUN_AGENT, Session
from hc.session.stop import StopSwitch
from hc.wire.codec import Observation, parse

NOTES = AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes")
CANARY = "CANARY-7f3a9e-do-not-log"


def element(ref: str, role: str, label: str | None = None, *, flags: Sequence[str] = ("enabled",),
            value: str | None = None, near: str | None = None, secure: bool = False,
            fp: str | None = None, container: str = "none", subrole: str | None = None,
            in_web: bool | None = False, window_default_button: bool | None = False,
            in_search: bool | None = False, in_toolbar: bool | None = False,
            autocomplete: bool | None = False) -> dict[str, Any]:  # fmt: skip
    """One wire element. `container` defaults to "none": these fixtures model a standard window (F137);
    `subrole` null and `in_web` false: a native element with no subrole (F186)."""
    digits = "".join(c for c in ref if c.isdigit())
    return {"ref": ref, "role": role, "label": label, "value": value, "near": near, "secure": secure,
            "frame": {"x": 1, "y": 1, "w": 10, "h": 10}, "flags": list(flags),
            "fingerprint": fp or f"fp_{int(digits):016x}", "container": container, "subrole": subrole,
            "in_web": in_web, "window_default_button": window_default_button, "in_search": in_search,
            "in_toolbar": in_toolbar, "autocomplete": autocomplete}  # fmt: skip


def observation(agent: str = "agt_cli", name: str = "observation", **body: Any) -> Observation:
    message = copy.deepcopy(fixture(name))
    message["agent"] = agent
    message["body"].update(body)
    parsed = parse(json.dumps(message))
    assert isinstance(parsed, Observation)
    return parsed


SAME = "same"  # FakeLink(step_reply=SAME): a step observe gets `reply` like any other


class FakeLink:
    """Records every message sent; answers each observe with `reply` (None: never answers). A later observe
    (F179: the wait barrier's re-check) gets the same reply with a newer gen, as a real client would; tests
    may replace `reply` between observes (e.g. a focus change while a card waits). `step_reply` (F194): what a
    step observe (`body.step`) gets instead, None for no answer; SAME (default) is `reply`."""

    def __init__(self, reply: Observation | None, *, step_reply: Observation | str | None = SAME) -> None:
        self.sent: list[Any] = []
        self.inbox = once.Inbox(stopped=lambda: False)
        self.lost = asyncio.Event()
        self.reply = reply
        self.step_reply = step_reply
        self.observes = 0

    def step_observes(self) -> list[Any]:
        return [m for m in self.sent if getattr(m, "type", None) == "observe" and m.body.step is True]

    async def send(self, message: Any) -> None:
        self.sent.append(message)
        reply: Any = self.reply
        observe = getattr(message, "type", None) == "observe"
        if observe and message.body.step is True and not isinstance(self.step_reply, str):
            reply = self.step_reply
        if reply is not None and observe:
            if self.observes:
                body = reply.body.model_copy(update={"gen": reply.body.gen + self.observes})
                reply = reply.model_copy(update={"body": body})
            self.observes += 1
            await self.inbox.handle(reply)

    def types(self) -> list[str]:
        return [getattr(m, "type", "?") for m in self.sent]


class Spans:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def span(self, **fields: Any) -> None:
        self.rows.append(fields)


def labels_off(session: Session) -> Session:
    """F188: the pre-F188 run labels (Sends and Spends off) on the session's gate context, for tests whose
    point is a label turned off (the built-in labels are all on now)."""
    labels = dataclasses.replace(session.ctx.labels, sends=False, spends=False)  # type: ignore[arg-type]
    session.ctx = dataclasses.replace(session.ctx, labels=labels)
    return session


def new_session(lines: list[str] | None = None, hosts: frozenset[str] = frozenset(),
                target: AppRef = NOTES, language: str | None = "en",
                stop: StopSwitch | None = None) -> Session:  # fmt: skip
    """A session whose printed events go to `lines` (kept as `session.printed` for `turn()`), on `stop`
    (a fresh switch of its own unless given)."""
    sink: list[str] = [] if lines is None else lines
    session = Session(target=target, self_bundle_ids=hosts, emit=sink.append, clock=FakeClock(),
                      ui_language=language, stop=stop or StopSwitch())  # fmt: skip
    session.printed = sink  # type: ignore[attr-defined]
    return session


@dataclass
class Turn:
    code: int
    out: list[str]
    err: list[str]
    link: FakeLink
    session: Session
    spans: Spans
    provider: Any
    outcome: once.Outcome
    events: list[dict[str, Any]] = field(default_factory=list)

    def humans(self) -> list[str]:
        return [line for line in self.out if not line.startswith("{")]

    def text(self) -> str:
        return "\n".join(self.out + self.err)


async def turn(script: Sequence[Step] | Any, *, task: str = "Add bread to the note",
               reply: Any = "default", session: Session | None = None, budget: int | None = None,
               grace: float = 0.2, model: str = "fake-model", custom_host: bool = False,
               spans: Any = None, confirm: Any = None, link: FakeLink | None = None,
               limit_s: float = 10, floor: Any = None, loop: bool = False, max_steps: int | None = None,
               ask: Any = None) -> Turn:  # fmt: skip
    """One `run_turn`. F068: `loop` False (default) keeps the single planner pass these fixtures were written
    for; True runs the turn loop (Live only), with `max_steps` and the `ask` answer channel."""
    session = session or new_session()
    out: list[str] = session.printed  # type: ignore[attr-defined]  # events and turn lines, in order
    err: list[str] = []
    link = link or FakeLink(observation() if reply == "default" else reply)
    spans = spans or Spans()
    provider = script if hasattr(script, "stream") else FakeProvider(list(script))
    settings = RunSettings(provider=provider, model=model, reply_grace_s=grace, custom_host=custom_host,
                           loop=loop)  # fmt: skip
    if max_steps is not None:
        settings.max_steps = max_steps
    if budget is not None:
        settings.budget_tokens = budget
    io = TurnIO(send=link.send, inbox=link.inbox, lost=link.lost, clock=FakeClock(), timing=spans,
                out=out.append, err=err.append, confirm=confirm, ask=ask)  # fmt: skip
    if floor is not None:
        io.floor = floor  # F050/F051 Rev 2 § 11.1: the run's one gen floor, for tests that inspect it
    outcome = await asyncio.wait_for(run_turn(session, task, io, settings), limit_s)
    if outcome.stderr:
        err.append(outcome.stderr)
    events = [json.loads(line) for line in out if line.startswith("{")]
    return Turn(outcome.code, out, err, link, session, spans, provider, outcome, events)


def lines(*texts: str) -> list[Step]:
    return [Text(t + "\n") for t in texts]


def action(verb: Verb, target: str | None = None, *, n: int = 1, turn_id: str = "trn_t", app: AppRef = NOTES,
           **args: str | int) -> Action:  # fmt: skip
    return Action(id=ActionId.new(), agent=RUN_AGENT, app=app, verb=verb, target=target, args=args,
                  turn=TurnId(turn_id), line_no=n)  # fmt: skip


def steady(session: Session, table: Any, pid: int = 42) -> None:
    """F051: an armed-Live unit test that calls `Session.submit` directly (no run_once) gets a step observer
    that sees the turn's own screen again (gen + 1, + 2, ... for `pid`), and the turn's verified pid."""
    rows = [element(r.ref, r.role, r.label, flags=sorted(r.flags), fp=r.fingerprint,
                    container=r.container or "none") for r in table.rows]  # fmt: skip
    later = iter(range(1, 10_000))
    session._turn_pid = pid

    async def observe(_action: Any = None) -> Any:
        body = observation(elements=rows).body
        return body.model_copy(update={"gen": table.gen + next(later),
                                       "app": body.app.model_copy(update={"pid": pid})})  # fmt: skip

    session.steps.observe = observe
