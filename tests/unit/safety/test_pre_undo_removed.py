"""F063 (docs/sprints/F063.md § 0.5, T21; F062 P3): the temporary pre-undo guard is gone.

Live `put` and text-editing `keys` outside FixtureApp are no longer denied `deny.live_typing_no_undo` by the
real gate, and the dispatcher carries no "until undo is ready" note.
"""

import asyncio
import dataclasses
import importlib
import inspect

import pytest

from hc.act import dispatcher
from hc.core.action import Action, Verb
from hc.core.ids import ActionId
from hc.core.refs import AppRef
from hc.safety.gate import Gate, Mode
from hc.safety.intent import TargetInfo
from hc.safety.stages import default_stages
from unit.safety.gate_support import AGENT, all_on
from unit.safety.gate_support import ctx as gate_ctx

TEXTEDIT = AppRef(bundle_id="com.apple.TextEdit", pid=77, name="TextEdit")
FIELD = TargetInfo("AXTextArea", "Body")


def test_the_stage_and_its_module_are_gone() -> None:
    assert all(getattr(s, "name", "") != "pre_undo" for s in default_stages())
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("hc.safety.pre_undo")


def test_the_dispatcher_has_no_pre_undo_note() -> None:
    source = inspect.getsource(dispatcher)
    assert "until undo is ready" not in source and "pre_undo" not in source


@pytest.mark.parametrize(
    ("verb", "args"),
    [
        (Verb.PUT, {"text": "hello", "at": "end"}),
        (Verb.KEYS, {"combo": "cmd+v"}),
        (Verb.KEYS, {"combo": "delete"}),
    ],
)
def test_live_typing_in_textedit_is_not_denied_by_a_pre_undo_rule(verb: Verb, args: dict[str, str]) -> None:
    target = "e1" if verb is Verb.PUT else None
    a = Action(id=ActionId.new(), agent=AGENT, app=TEXTEDIT, verb=verb, target=target, args=args)
    c = dataclasses.replace(
        gate_ctx(Mode.LIVE, focus=FIELD, e1=FIELD), allowed_apps=(TEXTEDIT,), labels=all_on()
    )
    d = asyncio.run(Gate(default_stages()).decide(a, c))
    assert not any("live_typing_no_undo" in r for r in d.rule_ids), d.rule_ids
