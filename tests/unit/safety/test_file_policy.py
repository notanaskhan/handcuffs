"""file-tools (ADR 0079): the gate's side of the `files` tool beyond the matrix: the pinned ask floors, the
kind of an unknown operation, and the input body that a `file` decision may carry (rebuilt from the Action's
args, refused when the step's `files` args differ). Offline, fakes only."""

import json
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
from hc.safety.policy_stage import few_to_trash, file_situations
from hc.safety.rule_error import RulesError
from hc.wire.cu import FileFacts, FileStatItem
from unit.safety.test_policy_table import _set_cell

AGENT = AgentRef(id=AgentId("agt_files"), name="A")
FRONT = AppRef(bundle_id="com.apple.Safari", pid=4242, name="Safari")
SHOT = "shot_0123456789abcdef"
ITEMS = [
    FileStatItem(path="/Users/x/Downloads/a.dmg", name="a.dmg", kind="file", inside=None, id="1:2"),
    FileStatItem(path="/Users/x/Downloads/b.zip", name="b.zip", kind="file", inside=None, id="1:3"),
]
FACTS = FileFacts(count=2, folder="Downloads", overwrite=False, runnable=False, items=ITEMS)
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
                                  "items": "[]", "summary": "s"}  # fmt: skip
    full.update(args)
    return Action(id=ActionId.new(), agent=AGENT, app=FRONT, verb=Verb.FILE, args=full, turn=TurnId("trn_f"),
                  line_no=1)  # fmt: skip


def test_a_stat_names_the_operation_it_checks_for_and_nothing_else_does() -> None:
    assert file_args(_file(op="stat", purpose="trash"))["purpose"] == "trash"  # type: ignore[index]
    assert file_args(_file(op="stat")) is None and file_args(_file(op="list", purpose="trash")) is None
    assert file_args(_file(op="stat", purpose="list")) is None


def test_an_unknown_operation_is_the_strictest_file_kind() -> None:
    assert base_kind(_file(op="list")) is Kind.FILE_READ and base_kind(_file(op="zip")) is Kind.FILE_CHANGE
    assert base_kind(_file(op="shred")) is Kind.FILE_TRASH


@pytest.mark.parametrize("bad", [{"overwrite": 2}, {"count": 101}, {"count": "1"}, {"paths": ""},
                                 {"runnable": "0"}, {"extra": "x"}, {"items": "{}"}, {"items": "[1]"},
                                 {"items": '[{"path": "/a"}]'}, {"items": "nope"}])  # fmt: skip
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
                                     "judged": {"count": 2, "overwrite": False, "runnable": False,
                                                "items": [i.model_dump() for i in ITEMS]},
                                     "purpose": None}  # fmt: skip
    assert action.args["summary"] == "Move a.dmg and b.zip from Downloads to the Trash?"


def test_a_step_whose_files_args_differ_from_what_the_gate_judged_gets_no_body() -> None:
    _, view = build(TRASH, "trash", FACTS, shot_id=SHOT, agent=AGENT, app=FRONT, turn=TurnId("trn_f"),
                    line_no=1)  # fmt: skip
    other, _ = build(FileReq("trash", ("~/Documents",)), "trash", FACTS, shot_id=SHOT, agent=AGENT, app=FRONT,
                     turn=TurnId("trn_f"), line_no=1)  # fmt: skip
    assert input_body(_decision(), other, _ctx(view)) is None  # the view's step names other paths
    fewer = FileFacts(count=2, folder="Downloads", overwrite=False, runnable=False, items=ITEMS[:1])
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


def _items(*insides: int | None, kind: str = "file") -> str:
    rows = [{"id": f"1:{i}", "inside": n, "kind": kind, "name": f"n{i}", "path": f"/Users/x/n{i}"}
            for i, n in enumerate(insides)]  # fmt: skip
    return json.dumps(rows)


def test_a_small_trash_is_the_trash_few_row_and_anything_else_the_delete_row() -> None:
    """ADR 0081: at most 10 items in all just runs; more, unknown or malformed facts ask."""
    ten = _file(op="trash", count=10, items=_items(*([None] * 10)))
    assert few_to_trash(ten)
    assert not few_to_trash(_file(op="trash", count=11, items=_items(*([None] * 11))))
    assert few_to_trash(_file(op="trash", count=1, items=_items(9, kind="folder")))  # 1 + 9 inside
    assert not few_to_trash(_file(op="trash", count=1, items=_items(10, kind="folder")))  # 11 in all
    assert not few_to_trash(_file(op="trash", count=1, items=_items(None, kind="folder")))  # uncounted
    assert not few_to_trash(_file(op="trash", count=2, items=_items(None)))  # count and items disagree
    assert not few_to_trash(_file(op="trash", count=1, items="not json"))
    assert not few_to_trash(_file(op="shred", count=1, items=_items(None)))  # unknown op: strictest
    assert not few_to_trash(_file(op="trash", count=0, items="[]"))
    kinds = (Kind.FILE_TRASH,)
    assert file_situations(ten, kinds) == {Situation.TRASH_FEW}
    assert file_situations(_file(op="trash", count=1, items="[]"), kinds) == {Situation.DELETE_CONTROL}
