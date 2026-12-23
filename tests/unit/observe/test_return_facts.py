"""return-smart (protocol v1.13, ADR 0071): elements carry `in_search`, `in_toolbar` and `autocomplete`,
mapped onto rows and the resolver's TargetInfo, never rendered; both looks of a fresh focus must agree."""

import json
from pathlib import Path
from typing import Any

import pytest

from hc.observe.table import ElementTable, Row, render
from hc.session.resolver import ShownResolver, merge_looks
from hc.wire import codec

ROOT = Path(__file__).parents[3]
FIXTURE = ROOT / "protocol/fixtures/valid/observation--return-facts.json"


def body() -> Any:
    message = codec.parse(FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(message, codec.Observation)
    return message.body


def test_the_facts_reach_the_rows_and_the_focus() -> None:
    table = ElementTable.from_observation(body())
    facts = {r.ref: (r.in_search, r.in_toolbar, r.autocomplete) for r in table.rows}
    assert facts == {"e1": (False, True, True), "e2": (True, False, True), "e3": (False, False, False),
                     "e4": (None, None, None)}  # fmt: skip
    resolver = ShownResolver()
    resolver.load(table, frozenset(facts))
    focus = resolver.focused()
    assert focus is not None
    assert (focus.role, focus.in_search, focus.autocomplete) == ("AXComboBox", True, True)
    assert resolver.window_title() == "YouTube - Google Chrome"


def test_they_are_never_rendered() -> None:
    text = render(ElementTable.from_observation(body()))
    for word in ("in_search", "in_toolbar", "autocomplete", "landmark", "toolbar"):
        assert word not in text


@pytest.mark.parametrize("name", ["in_search", "in_toolbar", "autocomplete"])
@pytest.mark.parametrize("value", ["yes", 1, 0.0])
def test_row_refuses_a_non_bool(name: str, value: object) -> None:
    with pytest.raises(ValueError):
        Row("e1", "AXTextField", **{name: value})  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["in_search", "in_toolbar", "autocomplete"])
def test_two_looks_that_disagree_are_unknown(name: str) -> None:
    shown = Row("e3", "AXComboBox", fingerprint="fp_1", container="none", in_web=True, in_search=True,
                in_toolbar=False, autocomplete=True)  # fmt: skip
    fresh = Row("e5", "AXComboBox", fingerprint="fp_1", container="none", in_web=True, in_search=True,
                in_toolbar=False, autocomplete=True)  # fmt: skip
    assert merge_looks(shown, fresh) is not None
    other = Row(**{**{k: getattr(fresh, k) for k in Row.__slots__}, name: None})  # type: ignore[arg-type]
    assert merge_looks(shown, other) is None


def test_every_valid_observation_fixture_has_the_three_keys() -> None:
    for path in sorted((ROOT / "protocol/fixtures/valid").glob("observation*.json")):
        for element in json.loads(path.read_text(encoding="utf-8"))["body"]["elements"]:
            assert {"in_search", "in_toolbar", "autocomplete"} <= element.keys(), path.name
