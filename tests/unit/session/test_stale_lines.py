"""F067 plan_stale between lines, the pure half (docs/sprints/F067.md § 2.3, Rev 2 R1, R6): the turn's
baseline and the structural-change rule (title or net row count; balanced pairs are only `rows_changed`)."""

import time
from typing import Any

import pytest

from hc.decide.from_action import ScreenChange
from hc.session.stale_lines import PLAN_STALE, Baseline, change
from hc.wire.observe import ObservationBody
from unit.session.run_support import element, observation

ROWS = [
    element("e1", "AXStaticText", None, value="0", fp="fp_00000000000000a0"),
    element("e8", "AXButton", "Bold", fp="fp_00000000000000a1"),
    element("e9", "AXButton", "Italic", fp="fp_00000000000000a2"),
    element("e12", "AXCheckBox", "Wrap", value="0", fp="fp_00000000000000a3"),
]


def body(rows: list[dict[str, Any]] | None = None, *, gen: int = 41, title: str | None = "Note",
         truncated: bool = False) -> ObservationBody:  # fmt: skip
    b = observation(elements=rows if rows is not None else ROWS).body
    window = None if b.window is None else b.window.model_copy(update={"title": title})
    return b.model_copy(update={"gen": gen, "window": window, "truncated": truncated})


def acted(b: ObservationBody) -> Baseline:
    base = Baseline.of(b)
    base.acted = True
    return base


def swap(ref: str, *, fp: str | None = None, **update: Any) -> list[dict[str, Any]]:
    if fp is not None:
        update["fingerprint"] = fp
    return [dict(r, **update) if r["ref"] == ref else r for r in ROWS]


def test_the_rule_id() -> None:
    assert PLAN_STALE == "deny.plan_stale"


def test_nothing_before_an_act_or_a_wait() -> None:
    base = Baseline.of(body())
    assert base.acted is False
    more = [*ROWS, element("e20", "AXSheet", "Save?", fp="fp_00000000000000c0")]
    assert change(base, body(more, gen=42), waited=False) is None
    assert change(base, body(more, gen=42), waited=True) is not None  # Rev 2 R6: after a wait


def test_no_change_is_none() -> None:
    assert change(acted(body()), body(gen=42), waited=False) is None


def test_balanced_pairs_are_not_structural() -> None:  # Rev 2 R1, P2a-P2d (mutant M21)
    base = acted(body())
    cases = [
        swap("e1", value="7", fp="fp_00000000000000b0"),  # a static text value change
        swap("e12", value="1", fp="fp_00000000000000b1"),  # a checkbox value 0 -> 1
        swap("e8", label="Pause", fp="fp_00000000000000b2"),  # a label flip
        swap("e9", frame={"x": 40, "y": 1, "w": 10, "h": 10}, fp="fp_00000000000000b3"),  # a frame shift
        swap("e8", flags=["enabled", "selected"]),  # a flag change, same fingerprint
    ]
    for rows in cases:
        assert change(base, body(rows, gen=42), waited=False) is None


def test_a_sheet_opening_is_structural() -> None:  # P2f
    more = [*ROWS, *(element(f"e2{i}", "AXButton", f"B{i}", fp=f"fp_{0xD0 + i:016x}") for i in range(3))]
    got = change(acted(body()), body(more, gen=42), waited=False)
    assert got == ScreenChange(rows_added=3, rows_removed=0, rows_changed=0, title_changed=False,
                               same_gen=False, refs_missing=0, refs_moved=0)  # fmt: skip


def test_net_change_with_pairs_reports_both() -> None:
    rows = [*swap("e1", value="7", fp="fp_00000000000000b0")[:3]]  # e1 changed, e12 gone
    got = change(acted(body()), body(rows, gen=42), waited=False)
    assert got is not None and (got.rows_added, got.rows_removed, got.rows_changed) == (0, 1, 1)


def test_a_title_change_is_structural() -> None:  # every fingerprint changes with it (ADR 0008)
    renamed = [dict(r, fingerprint="fp_e" + r["fingerprint"][4:]) for r in ROWS]
    got = change(acted(body()), body(renamed, gen=42, title="Other"), waited=False)
    assert got is not None and got.title_changed and got.rows_changed == 4
    assert got.rows_added == got.rows_removed == 0


def test_no_title_and_empty_title_are_the_same() -> None:
    assert change(acted(body(title=None)), body(gen=42, title=""), waited=False) is None


def test_a_truncated_equal_count_walk_is_not_structural() -> None:  # Rev 2 R1
    rows = swap("e8", label="Other", fp="fp_00000000000000b4")
    assert change(acted(body()), body(rows, gen=42, truncated=True), waited=False) is None


def test_same_gen_is_reported() -> None:
    more = [*ROWS, element("e20", "AXButton", "New", fp="fp_00000000000000c1")]
    got = change(acted(body()), body(more, gen=41), waited=False)
    assert got is not None and got.same_gen


def test_duplicate_fingerprints_count_as_a_multiset() -> None:
    twins = [*ROWS, element("e30", "AXButton", "Bold", fp="fp_00000000000000a1")]
    got = change(acted(body()), body(twins, gen=42), waited=False)
    assert got is not None and got.rows_added == 1


@pytest.mark.timing
def test_change_is_fast_at_400_rows() -> None:  # § 8: well under 0.5 ms at p95 is the target; bound loosely
    rows = [element(f"e{i}", "AXButton", f"B{i}", fp=f"fp_{i:016x}") for i in range(1, 401)]
    base = acted(body(rows))
    fresh = body(rows[:-1], gen=42)
    start = time.perf_counter()
    for _ in range(100):
        change(base, fresh, waited=False)
    assert (time.perf_counter() - start) / 100 < 0.005


@pytest.mark.asyncio
async def test_judge_treats_a_raised_error_as_stale() -> None:  # X2
    """Any error while judging (here the decisions check raises) is `stale`: the step is refused."""
    from hc.core.action import Verb
    from hc.session.stale_lines import judge
    from unit.session.run_support import action

    class Checks:
        async def plan_stale(self, _: object) -> object:
            raise RuntimeError("boom")

    class Broken:
        checks = Checks()

        def __getattr__(self, name: str) -> object:
            raise RuntimeError(name)

    screen = ScreenChange(rows_added=1, rows_removed=0, rows_changed=0, title_changed=False, same_gen=False)
    assert await judge(Broken(), action(Verb.TAP, "e8"), screen) is True
