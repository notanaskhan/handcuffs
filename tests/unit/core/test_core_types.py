"""F004: core types (docs/sprints/F004.md)."""

import ast
import dataclasses
import re
import sys
from pathlib import Path
from typing import Any

import pytest

from hc.core.action import Action, IntentClass, Verb
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.wire.common import AppRef as WireAppRef

ROOT = Path(__file__).parents[3]
AGENT = AgentRef(id=AgentId("agt_1"), name="Agent")
APP = AppRef(bundle_id="com.apple.Notes", pid=4242, name="Notes")


def make(**overrides: Any) -> Action:
    fields: dict[str, Any] = {
        "id": ActionId("act_1"),
        "agent": AGENT,
        "app": APP,
        "verb": Verb.TAP,
        "args": {},
    }
    fields.update({"target": "e1", **overrides})
    return Action(**fields)


@pytest.mark.parametrize("field", ["agent", "app", "verb", "id"])
def test_action_requires_field(field: str) -> None:
    fields: dict[str, Any] = dict(id=ActionId("act_1"), agent=AGENT, app=APP, verb=Verb.TAP, args={})
    del fields[field]
    with pytest.raises(TypeError):
        Action(**fields)


@pytest.mark.parametrize("field", ["agent", "app", "verb", "id"])
def test_action_rejects_none(field: str) -> None:
    with pytest.raises(TypeError):
        make(**{field: None})


@pytest.mark.parametrize(
    "overrides",
    [
        {"agent": "agt_1"},
        {"app": WireAppRef(bundle_id="com.apple.Notes", pid=4242, name="Notes")},
        {"verb": "tap"},
        {"id": "act_1"},
        {"target": "button"},
        {"intent": "send"},
        {"args": [("a", 1)]},
        {"args": {"flag": True}},
        {"args": {"text": ["x"]}},
        {"args": {"text": {"nested": "x"}}},
        {"args": {1: "x"}},
        {"turn": "trn_1"},
        {"line_no": 0},
        {"line_no": True},
    ],
)
def test_action_rejects_wrong_types(overrides: dict[str, Any]) -> None:
    with pytest.raises((TypeError, ValueError)):
        make(**overrides)


def test_action_is_immutable_and_copies_args() -> None:
    args = {"text": "milk"}
    action = make(verb=Verb.PUT, args=args)
    args["text"] = "changed"
    assert action.args["text"] == "milk"
    with pytest.raises(dataclasses.FrozenInstanceError):
        action.verb = Verb.TAP  # type: ignore[misc]
    with pytest.raises(TypeError):
        action.args["text"] = "x"  # type: ignore[index]


@pytest.mark.parametrize(("cls", "prefix"), [(AgentId, "agt_"), (TurnId, "trn_"), (ActionId, "act_")])
def test_ids_unique_prefixed_and_wire_shaped(cls: type[AgentId], prefix: str) -> None:
    ids = [cls.new() for _ in range(10_000)]
    assert len(set(ids)) == 10_000
    pattern = re.compile(rf"{prefix}[A-Za-z0-9_-]{{1,64}}")
    assert all(i.startswith(prefix) and pattern.fullmatch(i) for i in ids)


@pytest.mark.parametrize("bad", ["agt_x\n", "act_x", "", "agt_", "agt_" + "a" * 65, "agt_a b"])
def test_bad_agent_ids_raise(bad: str) -> None:
    with pytest.raises(ValueError):
        AgentId(bad)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"bundle_id": "com apple", "pid": 1, "name": "x"},
        {"bundle_id": "com.apple.Notes", "pid": 0, "name": "x"},
        {"bundle_id": "com.apple.Notes", "pid": True, "name": "x"},
        {"bundle_id": "com.apple.Notes", "pid": 1, "name": None},
    ],
)
def test_app_ref_validates(kwargs: dict[str, Any]) -> None:
    with pytest.raises((TypeError, ValueError)):
        AppRef(**kwargs)


def test_app_ref_allows_not_running_pid() -> None:
    assert AppRef(bundle_id="com.apple.Safari", pid=None, name="Safari").pid is None


def test_verbs_match_plan_command_language() -> None:
    plan = (ROOT / "docs/plan.md").read_text(encoding="utf-8")
    block = plan.split("### 4.2 Command language", 1)[1].split("```", 2)[1]
    verbs = {line.split()[0] for line in block.splitlines() if line.strip()}
    assert {v.value for v in Verb} - {"bring_forward", "file", "integration"} == verbs  # runtime-only verbs
    assert len(Verb) == 16  # ADR 0079: file; ADR 0085: integration


def test_intent_classes_match_plan() -> None:
    expected = {
        "read",
        "navigate",
        "type",
        "send",
        "delete",
        "quit",
        "spend",
        "credential",
        "launch",
        "focus_change",
        "close",  # F195
    }  # F053
    assert {c.value for c in IntentClass} == expected


def test_core_imports_only_stdlib() -> None:
    for path in (ROOT / "brain/hc/core").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            for name in names:
                top = name.split(".")[0]
                assert top in sys.stdlib_module_names or name.startswith("hc.core"), f"{path.name}: {name}"


def test_strict_id_types() -> None:
    with pytest.raises(TypeError):
        AgentRef(id="agt_1", name="Agent")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        AgentRef(id=ActionId("act_1"), name="Agent")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", ["e1\n", "E1", "e", "e1234567", ""])
def test_target_pattern(bad: str) -> None:
    assert make(target="e1").target == "e1"
    with pytest.raises(ValueError):
        make(target=bad)


@pytest.mark.parametrize(
    "fields",
    [
        {"bundle_id": "com.apple.Notes", "pid": 1, "name": "Notes"},
        {"bundle_id": "com.apple.Notes", "pid": 2147483647, "name": "Notes"},
        {"bundle_id": "com.apple.Safari", "pid": None, "name": ""},
        {"bundle_id": "a" * 255, "pid": 7, "name": "n" * 255},
    ],
)
def test_core_app_ref_edges_are_wire_valid(fields: dict[str, Any]) -> None:
    core = AppRef(**fields)
    wire = WireAppRef(bundle_id=core.bundle_id, pid=core.pid, name=core.name)
    assert wire.model_dump() == fields


@pytest.mark.parametrize(
    "fields",
    [
        {"bundle_id": "com.apple.Notes", "pid": 2147483648, "name": "Notes"},
        {"bundle_id": "com.apple.Notes", "pid": 1, "name": "n" * 256},
        {"bundle_id": "a" * 256, "pid": 1, "name": "x"},
    ],
)
def test_core_rejects_what_the_wire_rejects(fields: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        AppRef(**fields)
    with pytest.raises(ValueError):
        WireAppRef(**fields)


def test_action_is_unhashable_and_compares_by_value() -> None:
    with pytest.raises(TypeError):
        hash(make())
    assert make() == make()
    assert make(turn=TurnId("trn_1"), line_no=3).line_no == 3


def test_rejected_id_values_are_not_echoed() -> None:
    with pytest.raises(ValueError) as info:
        AgentId("agt_secret value hunter2")
    assert "hunter2" not in str(info.value)
