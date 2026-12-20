"""F186: observation elements carry `subrole` and `in_web` (protocol v1.9), mapped onto rows and the
resolver's TargetInfo, never rendered (contract § 1.6, D3, I8; test step 1)."""

import json
from pathlib import Path
from typing import Any

import pytest

from hc.observe.table import ElementTable, Row, render
from hc.session.resolver import ShownResolver
from hc.wire import codec

ROOT = Path(__file__).parents[3]
FIXTURE = ROOT / "protocol/fixtures/valid/observation--search-fields.json"


def body() -> Any:
    message = codec.parse(FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(message, codec.Observation)
    return message.body


def test_from_observation_maps_both_facts() -> None:
    rows = ElementTable.from_observation(body()).rows
    facts = [(r.role, r.subrole, r.in_web) for r in rows]
    assert ("AXTextField", "AXSearchField", False) in facts
    assert ("AXTextField", "AXSearchField", True) in facts
    assert any(in_web is None for _, _, in_web in facts)


def test_resolver_passes_them_through() -> None:
    table = ElementTable.from_observation(body())
    resolver = ShownResolver()
    resolver.load(table, frozenset(r.ref for r in table.rows))
    focus = resolver.focused()
    assert focus is not None
    assert (focus.role, focus.subrole, focus.in_web) == ("AXTextField", "AXSearchField", False)


def test_not_rendered() -> None:
    table = ElementTable.from_observation(body())
    rows = tuple(Row(r.ref, r.role, r.label, r.value, r.near, r.frame, r.flags, r.secure, r.fingerprint,
                     r.container) for r in table.rows)  # fmt: skip
    stripped = ElementTable(table.gen, table.app_name, table.window_title, table.has_window, table.reach,
                            table.capability, rows, table.truncated)  # fmt: skip
    assert render(table) == render(stripped)
    assert "AXSearchField" not in render(table) and "in_web" not in render(table)


def test_brain_built_rows_default_to_unknown() -> None:
    row = Row("e1", "AXTextField", "Search", fingerprint="fp_0000000000000001", container="none")
    assert (row.subrole, row.in_web) == (None, None)


@pytest.mark.parametrize("subrole", ["AX Search", "x" * 65, "", "AXSearch\n", 5])
def test_row_refuses_a_bad_subrole(subrole: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        Row("e1", "AXTextField", subrole=subrole)  # type: ignore[arg-type]


def test_window_default_button_flows_through() -> None:
    table = ElementTable.from_observation(body())
    resolver = ShownResolver()
    resolver.load(table, frozenset(r.ref for r in table.rows))
    focus = resolver.focused()
    assert focus is not None and focus.window_default_button is False
    assert any(r.window_default_button is None for r in table.rows)
    assert Row("e1", "AXTextField").window_default_button is None


@pytest.mark.parametrize("value", ["true", 1, 0])
def test_row_refuses_a_bad_window_default_button(value: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        Row("e1", "AXTextField", window_default_button=value)  # type: ignore[arg-type]


@pytest.mark.parametrize("in_web", ["true", 1, 0])
def test_row_refuses_a_bad_in_web(in_web: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        Row("e1", "AXTextField", in_web=in_web)  # type: ignore[arg-type]


def test_every_valid_observation_fixture_has_both_keys() -> None:
    for path in sorted((ROOT / "protocol/fixtures/valid").glob("observation*.json")):
        for element in json.loads(path.read_text(encoding="utf-8"))["body"]["elements"]:
            assert {"subrole", "in_web", "window_default_button"} <= element.keys(), path.name
