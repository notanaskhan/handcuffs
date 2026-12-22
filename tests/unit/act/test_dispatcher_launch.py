"""F192 D10 (Rev 1 R3, R12) and features.json step 11: the act carries exactly the gate's resolved bundle id
(equal to the ticket body's); the line names the catalog entry, escaped and capped, never the planner's name.
Rehearsal's line is `planned: [Ada · Notes] open "Google Chrome" (com.google.Chrome)  (would do)`."""

import asyncio
import json
from typing import Any

from hc.act.dispatcher import Dispatched, Dispatcher
from hc.core.canonical import canonical_bytes
from hc.core.ids import AgentId
from hc.core.refs import AgentRef
from hc.safety.gate import Gate, Mode
from hc.safety.stages import default_stages
from hc.safety.tickets import TicketKeys
from hc.wire.codec import Act, dump, parse
from unit.safety.binding import ARM_ID
from unit.safety.launch_support import FIXTURE, ROWS, Entry, catalog, claims, ctx, launch
from unit.safety.ticket_support import Table

ADA = AgentRef(id=AgentId("agt_cli"), name="Ada")


def dispatcher(*, armed: bool = False) -> tuple[Dispatcher, list[str]]:
    lines: list[str] = []
    keys = TicketKeys()
    keys.new_session()
    d = Dispatcher(Gate(default_stages()), emit=lines.append, stopped=lambda: False, tickets=keys.issuer(),
                   armed=lambda: armed, arm_id=lambda: ARM_ID)  # fmt: skip
    return d, lines


def run(d: Dispatcher, *args: Any) -> Dispatched:
    return asyncio.run(d.dispatch(*args))


def test_act_bundle_equals_ticket_body() -> None:  # M3
    d, _ = dispatcher(armed=True)
    done = run(d, launch("google chrome", agent=ADA), ctx(registry=claims(ADA), resolver=Table()))
    assert done.event == "ready" and type(done.act) is Act and done.ticket is not None
    wire = json.loads(dump(parse(dump(done.act))))  # type: ignore[arg-type]
    body = {k: v for k, v in wire["body"].items() if k != "ticket"}
    assert canonical_bytes(body) == done.ticket.body_bytes
    assert body["args"] == {"op": "launch", "bundle_id": "com.google.Chrome"}
    assert body["app"] == {"bundle_id": "com.google.Chrome", "pid": None}


def test_rehearsal_line() -> None:
    d, lines = dispatcher()
    done = run(d, launch("google chrome", agent=ADA), ctx(mode=Mode.REHEARSAL, registry=claims(ADA)))
    assert done.event == "planned"
    assert lines[0] == 'planned: [Ada · FixtureApp] open "Google Chrome" (com.google.Chrome)  (would do)'
    assert 'open "Google Chrome" (com.google.Chrome)' in lines[0] and "(would do)" in lines[0]
    record = json.loads(lines[1])
    assert record["launch_bundle_id"] == "com.google.Chrome" and record["args"] == {"app": "google chrome"}


def test_line_name_escaped_and_capped() -> None:
    hostile = "Chrome\x1b[31m" + "x" * 80
    cat = catalog(Entry("com.example.hostile", hostile), Entry(FIXTURE.bundle_id, "FixtureApp", (42,)))
    assert cat.apps[0].name is None  # a control character: the name is scrubbed, by bundle id only
    long = "Q" * 80 + ' "quoted"'
    cat = catalog(*ROWS, Entry("com.example.long", long))
    d, lines = dispatcher()
    run(d, launch("com.example.long", agent=ADA), ctx(cat, mode=Mode.REHEARSAL, registry=claims(ADA)))
    shown = lines[0].split(" open ", 1)[1]
    assert shown == f'"{"Q" * 39}…" (com.example.long)  (would do)'
    cat = catalog(*ROWS, Entry("com.example.q", 'Say "hi"'))
    run(d, launch("com.example.q", agent=ADA), ctx(cat, mode=Mode.REHEARSAL, registry=claims(ADA)))
    assert lines[2].split(" open ", 1)[1] == '"Say \\"hi\\"" (com.example.q)  (would do)'


def test_nameless_entry_shows_the_id() -> None:
    cat = catalog(*ROWS, Entry("net.example.Chat", "\u200eChat"))
    d, lines = dispatcher()
    run(d, launch("net.example.Chat", agent=ADA), ctx(cat, mode=Mode.REHEARSAL, registry=claims(ADA)))
    assert lines[0] == "planned: [Ada · FixtureApp] open net.example.Chat  (would do)"


def test_unresolved_names_nothing() -> None:
    d, lines = dispatcher()
    run(d, launch("Frobnicator", agent=ADA), ctx(mode=Mode.REHEARSAL, registry=claims(ADA)))
    assert lines[0].startswith("denied: launch.unknown") and "Frobnicator" not in lines[0]
    assert "open (no app by that name)" in lines[0]
    assert json.loads(lines[1])["launch_bundle_id"] is None
