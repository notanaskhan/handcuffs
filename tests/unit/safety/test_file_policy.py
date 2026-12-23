"""file-tools (ADR 0079): the gate's side of the `files` tool beyond the matrix: the pinned ask floors, the
kind of an unknown operation, and the input body that a `file` decision may carry (rebuilt from the Action's
args, refused when the step's `files` args differ). Offline, fakes only."""

from types import SimpleNamespace
from typing import Any

import pytest

from hc.core.action import Action, Verb
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.cu.files import FileReq
from hc.cu.files_step import build
from hc.safety.cu_body import FINDER, file_args, input_body
from hc.safety.policy import Kind, Situation, parse_policy
from hc.safety.policy_kinds import base_kind
from hc.safety.rule_error import RulesError
from hc.wire.cu import FileFacts
from unit.safety.test_policy_table import _set_cell

AGENT = AgentRef(id=AgentId("agt_files"), name="A")
FRONT = AppRef(bundle_id="com.apple.Safari", pid=4242, name="Safari")
SHOT = "shot_0123456789abcdef"
FACTS = FileFacts(count=2, folder="Downloads", overwrite=False, runnable=False)
TRASH = FileReq("trash", ("~/Downloads/a.dmg", "~/Downloads/b.zip"))


@pytest.mark.parametrize(("situation", "kind"), [
    (Situation.DELETE_CONTROL, Kind.FILE_TRASH), (Situation.ORDINARY, Kind.FILE_TRASH),
    (Situation.FILE_OVERWRITE, Kind.FILE_CHANGE), (Situation.GRANT_CONTROL, Kind.FILE_OPEN),
])  # fmt: skip
def test_the_file_asks_are_pinned_floors(situation: Situation, kind: Kind) -> None:
    with pytest.raises(RulesError, match="pinned to ask"):
        parse_policy(_set_cell(situation, kind, "allow"))


def _file(**args: Any) -> Action:
    full: dict[str, str | int] = {"cu": "files", "op": "list", "paths": "~/a", "dest": "", "name": "",
                                  "window": "", "count": 1, "folder": "", "overwrite": 0, "runnable": 0,
                                  "summary": "s"}  # fmt: skip
    full.update(args)
    return Action(id=ActionId.new(), agent=AGENT, app=FRONT, verb=Verb.FILE, args=full, turn=TurnId("trn_f"),
                  line_no=1)  # fmt: skip


def test_an_unknown_operation_is_the_strictest_file_kind() -> None:
    assert base_kind(_file(op="list")) is Kind.FILE_READ and base_kind(_file(op="zip")) is Kind.FILE_CHANGE
    assert base_kind(_file(op="shred")) is Kind.FILE_TRASH


@pytest.mark.parametrize("bad", [{"overwrite": 2}, {"count": 101}, {"count": "1"}, {"paths": ""},
                                 {"runnable": "0"}, {"extra": "x"}])  # fmt: skip
def test_file_args_refuse_any_other_shape(bad: dict[str, Any]) -> None:
    assert file_args(_file(**bad)) is None


def _ctx(view: Any) -> Any:
    return SimpleNamespace(resolver=view)


def _decision() -> Any:
    return SimpleNamespace(action_id="act_files1", decision_id="dec_files1")


def test_the_body_is_rebuilt_from_the_action_and_names_finder() -> None:
    action, view = build(TRASH, "trash", FACTS, shot_id=SHOT, agent=AGENT, app=FRONT, turn=TurnId("trn_f"),
                         line_no=1)  # fmt: skip
    body = input_body(_decision(), action, _ctx(view))
    assert body is not None and body["member"] == "files"
    assert body["app"] == {"bundle_id": FINDER, "pid": None}
    assert body["args"]["files"] == {"op": "trash", "paths": list(TRASH.paths),
                                     "dest": None, "name": None, "window": None,
                                     "judged": {"count": 2, "overwrite": False,
                                                "runnable": False}}  # fmt: skip
    assert action.args["summary"] == "Move 2 items from Downloads to the Trash?"


def test_a_step_whose_files_args_differ_from_what_the_gate_judged_gets_no_body() -> None:
    _, view = build(TRASH, "trash", FACTS, shot_id=SHOT, agent=AGENT, app=FRONT, turn=TurnId("trn_f"),
                    line_no=1)  # fmt: skip
    other, _ = build(FileReq("trash", ("~/Documents",)), "trash", FACTS, shot_id=SHOT, agent=AGENT, app=FRONT,
                     turn=TurnId("trn_f"), line_no=1)  # fmt: skip
    assert input_body(_decision(), other, _ctx(view)) is None  # the view's step names other paths
    fewer = FileFacts(count=1, folder="Downloads", overwrite=False, runnable=False)
    judged_less, _ = build(TRASH, "trash", fewer, shot_id=SHOT, agent=AGENT, app=FRONT, turn=TurnId("trn_f"),
                           line_no=1)  # fmt: skip
    assert input_body(_decision(), judged_less, _ctx(view)) is None


def test_a_non_files_member_never_carries_files_args() -> None:
    from hc.safety.cu_body import CuStep

    step = CuStep(shot_id=SHOT, member="left_click", args={
        "point": {"x": 1, "y": 1}, "to": None, "text": None, "direction": None, "amount": None,
        "repeat": None, "duration_ms": None, "mods": None, "files": {"op": "trash"}})  # fmt: skip
    action = Action(id=ActionId.new(), agent=AGENT, app=FRONT, verb=Verb.TAP,
                    args={"cu": "left_click", "x": 1, "y": 1}, target="e1", turn=TurnId("trn_f"),
                    line_no=1)  # fmt: skip
    assert input_body(_decision(), action, _ctx(SimpleNamespace(cu_step=step))) is None
