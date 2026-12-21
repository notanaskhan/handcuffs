"""F063 (docs/sprints/F063.md § 0.2, Rev 2 V8): an undo's `put … at range` becomes the wire `replace_range` only
in its exact shape; anything else records no act body, so no ticket can be minted for it."""

from types import SimpleNamespace
from typing import Any

import pytest

from hc.core.action import Verb
from hc.safety import ticket_body
from unit.safety.gate_support import action

GOOD: dict[str, Any] = {"text": "", "at": "range", "location": 4, "length": 4, "expect": "more"}


def wire(args: dict[str, Any]) -> dict[str, Any] | None:
    a = action(Verb.PUT, "e7", args=args)
    return ticket_body._wire_args(a, SimpleNamespace(resolver=None))  # type: ignore[arg-type]


def test_the_exact_shape_maps_to_replace_range_with_expect() -> None:
    assert wire(GOOD) == {"op": "replace_range", "text": "", "location": 4, "length": 4, "expect": "more"}


def test_a_restored_text_and_utf16_lengths() -> None:
    args = {**GOOD, "text": "old", "length": 3, "expect": "é😀"}  # é is 1 unit, the emoji 2
    assert wire(args) == {"op": "replace_range", "text": "old", "location": 4, "length": 3, "expect": "é😀"}


@pytest.mark.parametrize(
    "change",
    [
        {"expect": None},  # missing
        {"extra": "x"},
        {"location": "4"},
        {"length": "4"},
        {"expect": 4},
        {"text": 0},
        {"location": -1},
        {"length": 0, "expect": ""},
        {"length": 3},  # expect is 4 units
        {"length": 5},
    ],
)
def test_any_other_shape_has_no_act_body(change: dict[str, Any]) -> None:
    args = {**GOOD, **change}
    args = {k: v for k, v in args.items() if v is not None}
    assert wire(args) is None


def test_bools_are_not_offsets() -> None:
    a = action(Verb.PUT, "e7", args={**GOOD, "location": 4})
    assert ticket_body._wire_args(a, SimpleNamespace(resolver=None)) is not None  # type: ignore[arg-type]
    # Action.args accepts only str | int; a bool is an int subclass, so the mapper must refuse it itself
    bad = action(Verb.PUT, "e7", args={**GOOD, "length": True, "expect": "m"})
    assert ticket_body._wire_args(bad, SimpleNamespace(resolver=None)) is None  # type: ignore[arg-type]


@pytest.mark.parametrize("at", ["end", "start", "selection", "replace"])
def test_planner_puts_are_unchanged(at: str) -> None:
    out = wire({"text": "x", "at": at})
    assert out is not None and out["op"] == ("set" if at == "replace" else "insert")
