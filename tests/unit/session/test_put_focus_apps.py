"""interact (human 2026-12-22): `put focus "<text>"` across apps, and read-only verbs never refused.

The same general move must work in every kind of app: a native app whose search field only appears after the
Search button is clicked, a browser page with a search box and results, an Electron app, a chat/compose box
and a rename field in a dialog. Armed Live, through `Session.submit` on the keys_focus_support rig (the
session's real Gate, step check, tickets and ActSender; every act `verified`).
"""

from typing import Any

import pytest

from hc.core.action import Verb
from hc.core.refs import AppRef
from hc.safety.focus_moved import NO_FOCUS
from hc.safety.gate import Outcome
from hc.session.resolver import ADOPTED_BASE
from unit.session.keys_focus_support import ALL_ON, PID, Rig, rules
from unit.session.run_support import element

pytestmark = pytest.mark.usefixtures("no_lost_tasks")

FOCUS = ("enabled", "editable", "focused")
EDIT = ("enabled", "editable")
NATIVE = AppRef(bundle_id="com.example.Notebook", pid=PID, name="Notebook")
CHROME = AppRef(bundle_id="com.google.Chrome", pid=PID, name="Google Chrome")
ELECTRON = AppRef(bundle_id="com.granola.app", pid=PID, name="Granola")
CHAT = AppRef(bundle_id="com.tinyspeck.slackmacgap", pid=PID, name="Slack")
FIELD_FP = "fp_00000000000000f1"


def search_button() -> dict[str, Any]:
    return element("e5", "AXButton", "Search", fp="fp_0000000000000005")


def note_list() -> dict[str, Any]:
    return element("e6", "AXList", "Notes", fp="fp_0000000000000006")


def field(role: str, label: str, *, in_web: bool, subrole: str | None = None, container: str = "none",
          flags: tuple[str, ...] = FOCUS, secure: bool = False,
          fp: str = FIELD_FP) -> dict[str, Any]:  # fmt: skip
    return element("e9", role, label, flags=flags, fp=fp, in_web=in_web, subrole=subrole, container=container,
                   secure=secure)  # fmt: skip


# Each app: (target, the turn's screen (no field yet), the screen once the box is open and focused)
APPS: dict[str, tuple[AppRef, list[dict[str, Any]], list[dict[str, Any]]]] = {
    "native search field after clicking Search": (
        NATIVE, [search_button(), note_list()],
        [search_button(), note_list(), field("AXTextField", "Search", in_web=False, subrole="AXSearchField")],
    ),
    "browser page search box with results": (
        CHROME, [element("e10", "AXWebArea", "Page", fp="fp_000000000000000a", in_web=True)],
        [element("e10", "AXWebArea", "Page", fp="fp_000000000000000a", in_web=True),
         field("AXTextField", "Search", in_web=True, subrole="AXSearchField"),
         element("e11", "AXLink", "lofi hip hop radio", fp="fp_000000000000000b", in_web=True)],
    ),
    "electron app search input": (
        ELECTRON, [search_button()], [search_button(), field("AXTextField", "Search", in_web=True)],
    ),
    "chat compose box": (
        CHAT, [element("e3", "AXButton", "general", fp="fp_0000000000000003", in_web=True)],
        [element("e3", "AXButton", "general", fp="fp_0000000000000003", in_web=True),
         field("AXTextArea", "Message #general", in_web=True)],
    ),
    "rename field in a dialog": (
        NATIVE, [note_list()], [note_list(), field("AXTextField", "Name", in_web=False, container="sheet")],
    ),
}  # fmt: skip


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(APPS))
async def test_put_focus_types_into_the_box_that_just_opened(name: str) -> None:
    target, turn, opened = APPS[name]
    rig = Rig(lambda i: opened, turn=turn, target=target, labels=ALL_ON)
    assert not any(e["fingerprint"] == FIELD_FP for e in turn)  # the box is not in the turn's table
    _, done = await rig.submit(Verb.PUT, None, text="opus", at="end")
    assert NO_FOCUS not in rules(done)
    assert done.decision is not None and done.decision.outcome is not Outcome.DENY, rules(done)
    if done.decision.outcome is Outcome.ALLOW:
        (act,) = rig.acts()
        assert act.body.target is not None and act.body.target.fingerprint == FIELD_FP
        assert act.body.focus_fp == FIELD_FP  # the client types only while that box still has focus
        assert act.body.target.ref == f"e{ADOPTED_BASE}"
    else:  # the dialog's field may ask first (a modal is on screen): what it asks about is that field
        assert done.event == "held" and rig.acts() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["native search field after clicking Search", "browser page search box with "
                                  "results"])  # fmt: skip
async def test_return_in_a_search_box_that_just_opened_just_runs(name: str) -> None:
    target, turn, opened = APPS[name]
    rig = Rig(lambda i: opened, turn=turn, target=target, labels=ALL_ON)
    await rig.submit(Verb.PUT, None, text="opus", at="end")
    _, ret = await rig.submit(Verb.KEYS, combo="return")
    assert ret.decision is not None and ret.decision.outcome is Outcome.ALLOW, rules(ret)


@pytest.mark.asyncio
async def test_return_in_a_box_only_labelled_search_still_asks_once() -> None:
    # F186/ADR 0067: screen text never qualifies a field; an Electron box labelled "Search" with no search
    # role or subrole is a send (one tap). The prompt prefers the search button next to the box.
    target, turn, opened = APPS["electron app search input"]
    rig = Rig(lambda i: opened, turn=turn, target=target, labels=ALL_ON)
    await rig.submit(Verb.PUT, None, text="opus", at="end")
    _, ret = await rig.submit(Verb.KEYS, combo="return")
    assert ret.decision is not None and ret.decision.outcome is Outcome.CONFIRM_MUST, rules(ret)
    assert "always_confirm.send" in rules(ret) and "deny.secure_field" not in rules(ret)


NOT_TYPABLE = {
    "nothing focused": [search_button()],
    "a secure field": [search_button(), field("AXTextField", "Password", in_web=False, secure=True)],
    "a secure role": [search_button(), field("AXSecureTextField", "Password", in_web=True, flags=FOCUS)],
    "a focused button": [element("e5", "AXButton", "Search", flags=("enabled", "focused"), fp="fp_05")],
    "two focused": [field("AXTextField", "A", in_web=False),
                    field("AXTextField", "B", in_web=False, fp="fp_00000000000000f2")],
    "an editable but not text role": [element("e9", "AXGroup", "Canvas", flags=FOCUS, fp=FIELD_FP)],
}  # fmt: skip


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(NOT_TYPABLE))
async def test_put_focus_without_one_editable_focus_types_nothing(name: str) -> None:
    rig = Rig(lambda i: NOT_TYPABLE[name], turn=[search_button()], target=NATIVE, labels=ALL_ON)
    _, done = await rig.submit(Verb.PUT, None, text="hunter2", at="end")
    assert done.event == "denied" and done.decision is None
    assert rig.records()[-1]["rule_ids"] == [NO_FOCUS]
    assert rig.acts() == [] and rig.session.replan == NO_FOCUS  # nothing typed; the run looks again


@pytest.mark.asyncio
async def test_no_answer_to_the_focus_look_types_nothing() -> None:
    rig = Rig(lambda i: None, turn=[search_button()], target=NATIVE, labels=ALL_ON)
    _, done = await rig.submit(Verb.PUT, None, text="opus", at="end")
    assert done.event == "denied" and rig.records()[-1]["rule_ids"] == [NO_FOCUS] and rig.acts() == []


@pytest.mark.asyncio
async def test_the_adopted_ref_is_only_for_its_own_put() -> None:
    target, turn, opened = APPS["electron app search input"]
    rig = Rig(lambda i: opened, turn=turn, target=target, labels=ALL_ON)
    await rig.submit(Verb.PUT, None, text="opus", at="end")
    _, again = await rig.submit(Verb.PUT, f"e{ADOPTED_BASE}", text="x", at="end")
    assert again.event == "denied" and rig.records()[-1]["rule_ids"] == ["deny.unknown_ref"]


@pytest.mark.asyncio
@pytest.mark.parametrize("verb", [Verb.LOOK, Verb.FIND])
async def test_a_read_after_a_wait_is_never_refused_even_when_focus_moved(verb: Verb) -> None:
    # live Granola: tap Search, wait, look -> "Not allowed: look". A look IS the fresh look.
    target, turn, opened = APPS["electron app search input"]
    rig = Rig(lambda i: opened, turn=turn, target=target, labels=ALL_ON)
    await rig.submit(Verb.WAIT, ms=500)
    args = {"text": "opus"} if verb is Verb.FIND else {}
    _, done = await rig.submit(verb, **args)
    assert done.event != "denied" and all(r["event"] != "denied" for r in rig.records()), rig.records()
    assert rig.observes == 0  # no step check for a read
