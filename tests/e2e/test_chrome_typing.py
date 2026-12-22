"""chrome-typing: "open youtube in a new tab" in Chrome, through the real Session, Gate, Dispatcher, tickets,
ActSender and the app tree's progress feed, on a real Chrome walk (tests/fixtures/chrome, read-only capture).

Live evidence (2026-12-22 15:40, app build e50d82cd, Chrome frontmost): "✓ Pressing keys", "✓ Looking", then
"✓ Typing into Google Chrome" x3 and "Partly finished: 3 not allowed." The timing log shows each `put`'s act
`dispatch` span `failed` after the pre-act reach passed: the gate allowed all three. The client had no
`set` (the `put … replace` op) and answered `failed/unsupported`; the feed counted those as `denied` with no
line, so the panel kept a check and the end line said "not allowed". Fixed in the client (TextSet) and here
(app channel 1.8: a failed step is sent again as `failed`; `partial` + `steps_failed`)."""

import json
from pathlib import Path
from typing import Any

import pytest

from hc.app.result import classify
from hc.core.refs import AppRef
from hc.session import run_text as text
from hc.wire.codec import Observation
from unit.app.test_progress_live import live_feed
from unit.session.chrome_support import CHROME
from unit.session.run_support import element, observation
from unit.session.step_support import LiveRun, Turns, live_rig, play

pytestmark = pytest.mark.asyncio

WALK = Path(__file__).parents[1] / "fixtures" / "chrome" / "chrome-159-new-tab-walk.json"
ADDRESS = "e8"  # the front window's "Address and search bar" (three windows: e8, e44, e78)
TASK = "open youtube in a new tab"
PLANNER = (["keys cmd+t", "look"], [f'put {ADDRESS} "youtube.com" replace', "keys return", "look"],
           ['done "Opened YouTube in a new tab"'])  # fmt: skip


def chrome(*, focus: str | None, typed: str | None = None, gen: int = 41) -> Observation:
    rows = json.loads(WALK.read_text())["rows"]
    elements = []
    for r in rows:
        flags = [*r["flags"], *(["focused"] if r["ref"] == focus else [])]
        e = element(r["ref"], r["role"], r["label"], flags=flags, subrole=r["subrole"], in_web=r["in_web"],
                    fp=r["fingerprint"], value=typed if r["ref"] == focus else None)  # fmt: skip
        x, y, w, h = r["frame"]
        e["frame"] = {"x": x, "y": y, "w": w, "h": h}
        elements.append(e)
    app = {"bundle_id": CHROME.bundle_id, "name": CHROME.name, "pid": 4242}
    window = {"frame": {"x": 214, "y": 40, "w": 1586, "h": 986}, "title": "New tab - Google Chrome"}
    return observation(app=app, window=window, elements=elements, truncated=True, gen=gen)


def follow(run: LiveRun) -> None:
    """After cmd+t the front window's address bar holds the focus; after the put it holds the text."""

    def change(_index: int, body: Any) -> Any:
        acts = len(run.link.act_messages())
        focus = ADDRESS if acts >= 1 else None
        return chrome(focus=focus, typed="youtube.com" if acts >= 2 else None, gen=body.gen).body

    run.link.change = change


async def test_open_youtube_in_a_new_tab_types_into_the_address_bar_and_reaches_done() -> None:
    run = live_rig(target=CHROME, reply=chrome(focus=None))
    follow(run)
    got = await play(run, Turns(*PLANNER), loop=True, task=TASK)
    assert got.code == text.EXIT_OK, (got.err, run.denied_rules())
    assert run.denied_rules() == []
    acts = [(a.body.args.op, a.body.target.ref if a.body.target else None) for a in run.link.act_messages()]
    assert acts == [("keys", None), ("set", ADDRESS), ("keys", None)]
    [put] = [a for a in run.link.act_messages() if a.body.args.op == "set"]
    assert put.body.focus_fp == put.body.target.fingerprint  # the client's ladder judges the focus for `set`
    feed, sent = live_feed()
    for line in run.printed:
        feed(line)
    assert "failed" not in [p.kind for p in sent] and feed.counts.denied == 0
    assert classify("turn", got.code, feed.counts, None) == ("done", None)


async def test_a_put_the_app_fails_shows_as_failed_not_as_a_check_or_not_allowed() -> None:
    """The live shape: the gate allows, the client answers `failed/unsupported` (a client without `set`)."""
    run = live_rig(target=CHROME, reply=chrome(focus=None),
                   results=[("verified", None), ("failed", "unsupported")])  # fmt: skip
    follow(run)
    got = await play(run, Turns(*PLANNER), loop=True, task=TASK)
    assert run.denied_rules() == []  # nothing was denied by the gate
    feed, sent = live_feed()
    for line in run.printed:
        feed(line)
    puts = [(p.step, p.kind) for p in sent if p.verb == "put"]
    assert puts[:2] == [(puts[0][0], "acting"), (puts[0][0], "failed")]  # the same step, now a cross
    outcome = classify("turn", got.code, feed.counts, None)
    assert outcome in (("partial", "steps_failed"), ("failed", "steps_failed")), outcome


NOTES = AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes")
BODY = "e30"


def notes(*, new: bool, typed: str | None = None, gen: int = 41) -> Observation:
    """Notes' shape (walk of Notes 4.13, macOS 27.2.1): folder outline, the note list, the toolbar's New Note,
    and, after New Note, the new note's body: an empty, focused `AXTextArea` (AXValue reads no value)."""
    rows = [element("e1", "AXWindow", "All iCloud", flags=[], subrole="AXStandardWindow"),
            element("e2", "AXOutline", "Folders"), element("e3", "AXCell", "Notes, 100 notes"),
            element("e10", "AXButton", "New Note"), element("e11", "AXButton", "Delete"),
            element("e20", "AXCell", "Groceries"), element("e21", "AXCell", "Ideas")]  # fmt: skip
    if new:
        body = element(BODY, "AXTextArea", None, value=typed, flags=["enabled", "editable", "focused"])
        rows += [element("e22", "AXCell", "New Note", flags=["enabled", "selected"]), body]
    app = {"bundle_id": NOTES.bundle_id, "name": NOTES.name, "pid": 4343}
    window = {"frame": {"x": 351, "y": 120, "w": 1266, "h": 699}, "title": "All iCloud"}
    return observation(app=app, window=window, elements=rows, gen=gen)


@pytest.mark.parametrize(("where", "op"), [("at end", "insert"), ("replace", "set")])
async def test_write_a_new_note_reaches_done_through_the_gate(where: str, op: str) -> None:
    """The second live case (main bbb45f83, Notes frontmost, "Write a new note that says buy eggs and milk"):
    "✓ Clicking New Note", "✓ Looking at Notes", "✓ Typing into Notes" x3, "Partly finished: 3 not allowed".
    The timing log again shows each put's act `failed` in the client after the gate allowed it (an empty new
    note's body has no AXValue, which the client read as unreadable). The brain side: allowed."""
    run = live_rig(target=NOTES, reply=notes(new=False))

    def change(_index: int, body: Any) -> Any:
        acts = len(run.link.act_messages())
        return notes(new=acts >= 1, typed="buy eggs and milk" if acts >= 2 else None, gen=body.gen).body

    run.link.change = change
    planner = Turns(["tap e10", "look"], [f'put {BODY} "buy eggs and milk" {where}'],
                    ['done "Wrote the note"'])  # fmt: skip
    got = await play(run, planner, loop=True, task="Write a new note that says buy eggs and milk")
    assert got.code == text.EXIT_OK, (got.err, run.denied_rules())
    assert run.denied_rules() == []
    acts = [(a.body.args.op, a.body.target.ref if a.body.target else None) for a in run.link.act_messages()]
    assert acts == [("press", "e10"), (op, BODY)]
    feed, _ = live_feed()
    for line in run.printed:
        feed(line)
    assert classify("turn", got.code, feed.counts, None) == ("done", None)
