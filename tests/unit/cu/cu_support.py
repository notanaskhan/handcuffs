"""vision-core rig: an armed Live (or Rehearsal) session with a real ActSender, a fake client that answers
   `screen`, `hit_test` and `input` by script, and a fake computer-use provider replaying recorded tool_use
   turns.

Offline: no socket, no capture, no input. Every `input` the client receives is checked: it was taken from the
outbox once, and its ticket verifies with the session key (the independent reference verifier).
"""

import asyncio
import json
from dataclasses import dataclass, field, replace
from typing import Any

from hc.act.journal import UndoJournal
from hc.core.clock import FakeClock
from hc.core.refs import AppRef
from hc.providers.computer_use import CuContent, CuTurn, CuUsage
from hc.safety.tickets import TicketKeys
from hc.session import observe_once as once
from hc.session.act_send import ActSender
from hc.session.run_once import RunSettings, TurnIO, run_turn
from hc.session.session import CLI_RUN_PROFILE, Session
from hc.session.stop import StopSwitch
from hc.wire.codec import HitResult, InputResult, MapResult, ScreenResult, dump, parse
from hc.wire.cu import HitFacts, HitResultBody, InputResultBody, ScreenContext, ScreenResultBody
from hc.wire.integration import IntegrationOutcome
from hc.wire.map import MapElement, MapOutcome, MapResultBody
from hc.wire.outbox import ActOutbox
from unit.safety.ticket_support import reference_verify

ARM = "msg_testarm00001"
SAFARI = AppRef(bundle_id="com.apple.Safari", pid=None, name="Safari")
SHOT = "shot_0123456789abcdef"
SENDS_ON = replace(CLI_RUN_PROFILE, sends=True)
CTX = ScreenContext(app="Safari", bundle_id="com.apple.Safari", pid=4242, window_title="YouTube",
                    url="https://www.youtube.com/", focused=None, controls=[])  # fmt: skip


def facts(role: str | None = "AXButton", label: str | None = "Search", *, secure: bool = False,
          bundle: str = "com.apple.Safari", pid: int = 4242,
          near: str | None = None) -> HitFacts:  # fmt: skip
    return HitFacts(role=role, subrole=None, label=label, near=near, value=None, secure=secure, in_web=True,
                    container="none", in_search=False, in_toolbar=False, autocomplete=False,
                    default_button=False, bundle_id=bundle,
                    pid=pid,
                    fingerprint="fp_00000000000000aa", site=None)  # fmt: skip


def call(name: str, n: int = 1, **data: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_{name}_{n}", "name": name, "toolset_name": "computer",
            "input": data}  # fmt: skip


class FakeCu:
    """Replays turns; records every CuContent it was sent."""

    name, model = "fake", "claude-sonnet-5-6"

    def __init__(self, *turns: tuple[dict[str, Any], ...] | str) -> None:
        self.turns = list(turns)
        self.sent: list[CuContent] = []

    def new_history(self, system: str) -> list[Any]:
        return [system]

    async def step(self, history: Any, content: CuContent) -> CuTurn:
        self.sent.append(content)
        got = self.turns.pop(0) if self.turns else "All done."
        usage = CuUsage(input_tokens=1000, output_tokens=100, cache_read=4000)
        if isinstance(got, str):
            return CuTurn(calls=(), text=got, usage=usage, model_ms=5)
        return CuTurn(calls=got, stop_reason="tool_use", usage=usage, model_ms=5)


class FakeStreamCu(FakeCu):
    """Release 2: the same turns read as a stream. `between(i)` is awaited before call i (from 1) is
    yielded, so a test can hold the model's later calls until an earlier step has landed."""

    streams = True

    def __init__(self, *turns: tuple[dict[str, Any], ...] | str, between: Any = None, stop: str = "tool_use",
                 fail_after: int | None = None) -> None:  # fmt: skip
        super().__init__(*turns)
        self.between, self.stop, self.fail_after = between, stop, fail_after
        self.yielded: list[str] = []

    async def step_stream(self, history: Any, content: CuContent) -> Any:
        turn = await self.step(history, content)
        for i, c in enumerate(turn.calls):
            if self.fail_after is not None and i >= self.fail_after:
                from hc.providers.base import ProviderError

                raise ProviderError("stream ended early")
            if i and self.between is not None:
                await self.between(i)
            self.yielded.append(str(c["id"]))
            yield c
        stop = self.stop if turn.calls else turn.stop_reason
        yield replace(turn, stop_reason=stop, first_call_ms=3.0 if turn.calls else 0.0)


class FakeReader:
    """The Fast-role asked read (AskedReader's shape): a fixed reply; records the words it read."""

    def __init__(self, reply: Any) -> None:
        self.reply, self.read_words = reply, []  # type: list[tuple[str, ...]]

    async def read(self, words: tuple[str, ...], agent: Any, tag: str) -> Any:
        self.read_words.append(words)
        return self.reply


def sends_to(*names: str, source: str = "named", count: int = 1, **kw: Any) -> dict[str, Any]:
    return {"sends": [{"recipients": list(names), "source": source, "count_estimate": count}],
            "negated_or_held": False, "question": False, **kw}  # fmt: skip


NO_SENDS: dict[str, Any] = {"sends": [], "negated_or_held": False, "question": False}


class CuLink:
    """The fake client. `hits`: label per hit_test in order (a HitFacts, None for nothing there, or
    "refused"). `inputs`: (status, reason[, files outcome]) per input in order (default done)."""

    def __init__(self, key: str, hits: list[Any] | None = None,
                 inputs: list[tuple[str, str | None]] | None = None,
                 image: str = "AAAA") -> None:  # fmt: skip
        self.key, self.hits, self.inputs, self.image = key, list(hits or []), list(inputs or []), image
        self.sent: list[Any] = []
        self.inbox = once.Inbox(stopped=lambda: False)
        self.lost = asyncio.Event()
        self.sender: ActSender | None = None
        self.screens = 0
        self.map_groups: list[Any] = []  # v1.26 lists
        self.map_texts: list[Any] = []
        self.map_view: Any = {"x": 0, "y": 80, "w": 1400, "h": 1000}  # v1.27
        self.map_maps: list[Any] = []  # what each `map` request asked (MapBody)
        # per request in order: (elements, groups, texts)
        self.map_queue: list[tuple[list[Any], list[Any], list[Any]]] = []
        self.map_elements: list[MapElement] = []  # v1.25: what `map` answers (version 3, Safari 4242)
        self.map_page: tuple[str, str] = ("example.test", "Results")  # the map's (site, title)

    def of(self, kind: str) -> list[Any]:
        return [m for m in self.sent if m.type == kind]

    async def send(self, message: Any) -> None:
        self.sent.append(message)
        if message.type == "screen":
            self.screens += 1
            body = ScreenResultBody(reply_to=message.id, status="ok", reason=None, shot_id=SHOT, width=1280,
                                    height=831, image={"media_type": "image/jpeg", "data": self.image},
                                    cursor={"x": 10, "y": 10}, context=CTX,
                                    display={"w": 1280, "h": 831})  # type: ignore[arg-type]  # fmt: skip
            self.inbox.cu.deliver(ScreenResult(v=1, id="msg_screenres001", agent=message.agent, ts_ns=1,
                                               type="screen_result", body=body))  # fmt: skip
        elif message.type == "map":
            self.map_maps.append(message.body)
            if self.map_queue:
                self.map_elements, self.map_groups, self.map_texts = self.map_queue.pop(0)
            mapped = MapResultBody(reply_to=message.id, status="ok", reason=None, map_version=3,
                                 fingerprint="mfp_0123456789abcdef",
                                 app={"bundle_id": "com.apple.Safari", "pid": 4242}, site=self.map_page[0],
                                 title=self.map_page[1], stale=False, truncated=False, ms=4,
                                 elements=self.map_elements, groups=self.map_groups,
                                 texts=self.map_texts, view=self.map_view)  # type: ignore[arg-type]  # fmt: skip
            self.inbox.cu.deliver(MapResult(v=1, id="msg_mapresult01", agent=message.agent, ts_ns=1,
                                            type="map_result", body=mapped))  # fmt: skip
        elif message.type == "hit_test":
            got = self.hits.pop(0) if self.hits else facts()
            status = "refused" if got == "refused" else "none" if got is None else "ok"
            reason = "stale" if status == "refused" else None
            body = HitResultBody(reply_to=message.id, status=status, reason=reason,
                                 facts=got if isinstance(got, HitFacts) else None,
                                 screen={"x": 100, "y": 200})  # type: ignore[arg-type]  # fmt: skip
            self.inbox.cu.deliver(HitResult(v=1, id="msg_hitresult001", agent=message.agent, ts_ns=1,
                                            type="hit_result", body=body))  # fmt: skip
        elif message.type == "input":
            assert self.sender is not None and self.sender.outbox.take(message), "only an outbox input, once"
            assert reference_verify(self.key, json.loads(dump(message))), "the input's ticket must verify"
            assert parse(dump(message)) == message
            got = self.inputs.pop(0) if self.inputs else ("done", None)
            # ADR 0079: a third item is a `files` step's outcome; ADR 0082: a fourth is `changed`; v1.24: a
            # fifth is the stale refusal's `stale_why`
            status, reason, files, changed, stale_why = (*got, None, None, None)[:5]
            # ADR 0085: a third item that is an IntegrationOutcome is an `integration` step's answer
            integration = files if isinstance(files, IntegrationOutcome) else None
            mapped = files if isinstance(files, MapOutcome) else None  # v1.24: a `map_act` step's answer
            files = None if integration is not None or mapped is not None else files
            body = InputResultBody(action_id=message.body.action_id, status=status, reason=reason,  # type: ignore[arg-type]
                                   ms=3, files=files, changed=changed, integration=integration,
                                   stale_why=stale_why, map=mapped)  # fmt: skip
            self.inbox.cu.deliver(InputResult(v=1, id="msg_inputres0001", agent=message.agent, ts_ns=1,
                                              type="input_result", body=body))  # fmt: skip


@dataclass
class CuRun:
    session: Session
    link: CuLink
    provider: FakeCu
    printed: list[str]
    out: list[str] = field(default_factory=list)
    err: list[str] = field(default_factory=list)
    code: int = -1
    keys: Any = None  # the session's TicketKeys (ADR 0086 tests build a second, early session on them)

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.printed + self.out if line.startswith("{")]

    def denied_rules(self) -> list[str]:
        return [r["rule_ids"][0] for r in self.records() if r.get("event") == "denied"]


def rig(provider: FakeCu, *, hits: list[Any] | None = None, inputs: list[Any] | None = None,
        live: bool = True, target: AppRef = SAFARI, never_ask: bool = False) -> CuRun:  # fmt: skip
    printed: list[str] = []
    keys = TicketKeys()
    key = keys.new_session()
    switch = StopSwitch()
    link = CuLink(key, hits, inputs)
    clock = FakeClock()
    sender = ActSender(send=link.send, stopped=switch.is_stopped, clock=clock, outbox=ActOutbox(),
                       arm_id=lambda: ARM, emit=printed.append, timeout_s=1.0,
                       journal=UndoJournal())  # fmt: skip
    link.sender = sender
    session = Session(target=target, self_bundle_ids=frozenset(), emit=printed.append, tickets=keys.issuer(),
                      clock=clock, ui_language="en", stop=switch,
                      live=(lambda: True) if live else (lambda: False),
                      acts=sender, sends_never_ask=never_ask)  # fmt: skip
    session.ctx = replace(session.ctx, labels=SENDS_ON)
    return CuRun(session, link, provider, printed, keys=keys)


async def play(run: CuRun, task: str = "Search YouTube for lo-fi music", *, max_steps: int = 30,
               confirm: Any = None, prewarm: Any = None, follow_ups: Any = None,
               asked: Any = None) -> CuRun:  # fmt: skip
    settings = RunSettings(acting="vision", cu_provider=run.provider, loop=True, max_steps=max_steps,
                           cu_prewarm=prewarm, follow_ups=follow_ups, asked_reader=asked)  # fmt: skip
    io = TurnIO(send=run.link.send, inbox=run.link.inbox, lost=run.link.lost, clock=FakeClock(), timing=None,
                out=run.out.append, err=run.err.append, confirm=confirm)  # fmt: skip
    outcome = await asyncio.wait_for(run_turn(run.session, task, io, settings), 10)
    if outcome.stderr:
        run.err.append(outcome.stderr)
    run.code = outcome.code
    return run
