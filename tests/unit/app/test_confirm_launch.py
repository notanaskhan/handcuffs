"""F153 / F138 (b), evaluator item: a launch card's trusted `launch` line is the gate's own resolved bundle id
(`hard_deny.launch_target`), never the planner's app name; any other verb has none; a failure shows none."""

import asyncio
import json
from typing import Any

import pytest

from hc.app.prompter import AppPrompter, launch_for
from hc.core.action import Action, Verb
from hc.core.ids import ActionId
from hc.core.refs import AppRef
from hc.safety.gate import GateContext, Mode
from hc.session.confirm import ConfirmQueue
from unit.app.confirm_support import ADA, TASK, Lines, launch_request, make
from unit.session.support import FakeAsyncClock, settle

TEXTEDIT = AppRef(bundle_id="com.apple.TextEdit", pid=42, name="TextEdit")
NOTES = AppRef(bundle_id="com.apple.Notes", pid=43, name="Notes")


class NoTargets:
    def resolve(self, ref: str) -> None:
        return None


def ctx(*apps: AppRef) -> GateContext:
    return GateContext(resolver=NoTargets(), mode=Mode.LIVE, allowed_apps=apps)


def launch(app: str) -> Action:
    return Action(id=ActionId.new(), agent=ADA, app=NOTES, verb=Verb.LAUNCH, args={"app": app})


def test_launch_for_is_the_gates_resolution() -> None:  # (a); mutant: launch_for returns None
    resolve = launch_for(lambda: ctx(NOTES, TEXTEDIT))
    assert resolve(launch("TextEdit")) == "com.apple.textedit"  # the gate's folded bundle id, not the name
    assert resolve(launch("Pages")) is None  # not an allowed app: nothing to show
    tap, keys = make(Verb.TAP, {}).action, make(Verb.KEYS, {"combo": "cmd+q"}, target=None).action
    assert resolve(tap) is None and resolve(keys) is None


def test_a_failing_resolution_shows_no_launch_line() -> None:  # (a)
    def broken() -> GateContext:
        raise RuntimeError("no context")

    prompter = AppPrompter(send=lambda _: None, clock=FakeAsyncClock(), task=TASK, stopped=lambda: False,
                           err=lambda _: None, launch=launch_for(broken))  # fmt: skip
    assert prompter._launch_of(launch("TextEdit")) is None


@pytest.mark.asyncio
async def test_the_cards_launch_line_is_the_resolved_id_not_the_planners_name() -> None:  # (b)
    lines = Lines()
    clock = FakeAsyncClock()
    prompter = AppPrompter(send=lines, clock=clock, task=TASK, stopped=lambda: False, err=lambda _: None,
                           launch=launch_for(lambda: ctx(NOTES, TEXTEDIT)))  # fmt: skip
    queue = ConfirmQueue(prompter, clock=clock)
    task: asyncio.Task[Any] = asyncio.create_task(queue.submit(launch_request()))
    await settle()
    body = lines.shows()[0]
    assert body["launch"] == "com.apple.textedit"
    assert body["text"] == "TextEdit"  # the planner's name: untrusted, in the box only
    assert "TextEdit" not in json.dumps([body["launch"], body["action"], body["why"]])
    queue.cancel_all()
    await settle()
    assert task.done()


def test_card_line_is_the_folded_resolved_id() -> None:  # F192 D10, M25
    """The card's trusted line is the gate's resolved id folded for display (the F138 pattern is lowercase);
    the ticket side keeps the exact id."""
    from hc.app.confirm_card import card_body
    from hc.safety.hard_deny import launch_target
    from unit.safety.launch_support import FAKE
    from unit.safety.launch_support import ctx as catalog_ctx
    from unit.safety.launch_support import launch as catalog_launch

    context = catalog_ctx(FAKE)
    action = catalog_launch("Terminal")
    assert launch_for(lambda: context)(action) == "com.apple.terminal"
    assert launch_target(action, context)[0] == "com.apple.Terminal"  # the ticket body's id: exact
    request = launch_request()
    shown = card_body(request, card="cnf_" + "a" * 20, task=TASK, waiting=0, launch="com.apple.terminal")
    hidden = card_body(request, card="cnf_" + "a" * 20, task=TASK, waiting=0, launch="com.apple.Terminal")
    assert (
        shown["launch"] == "com.apple.terminal" and hidden["launch"] is None
    )  # the pattern hides exact case
