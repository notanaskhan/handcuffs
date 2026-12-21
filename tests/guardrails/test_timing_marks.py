"""ADR 0029: `make test` runs the suite on pytest-xdist workers and the `timing` tests afterwards in a serial
pass, so a wall-clock budget never shares the CPU with the parallel workers. A test that reads a wall clock
(time.perf_counter / time.monotonic / time.time, in its own body or through a module-level helper) must
carry `@pytest.mark.timing` (or a module `pytestmark`), unless it is listed in EXEMPT with a reason."""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2]
CLOCKS = {"perf_counter", "monotonic", "time"}
CLOCKS |= {f"{name}_ns" for name in CLOCKS}
# Tests that read a clock but assert no upper bound on real time, so load can't fail them. Each has a reason.
LOWER_BOUND = "only a lower bound on real time: load can only make it easier"
FAKE_CLOCK = "reads a fake clock's method of the same name; no real time is asserted"
NO_BOUND = "checks the clock's type and ordering, not how long anything took"
EXEMPT = {
    "tests/e2e/test_observe_cli.py::test_a_client_that_ignores_eof_still_gets_sigterm": LOWER_BOUND,
    "tests/unit/session/test_confirm_heads_up.py::test_clocks_have_monotonic": LOWER_BOUND,
    "tests/unit/core/test_clock.py::test_both_clocks_satisfy_the_protocol": NO_BOUND,
    "tests/unit/core/test_clock.py::test_system_clock_is_int_and_non_decreasing": NO_BOUND,
    "tests/unit/core/test_clock.py::test_fake_date_and_time_move_independently": FAKE_CLOCK,
    "tests/unit/session/test_router.py::"
    "test_stop_is_answered_with_stopped_and_the_count_with_no_clock_wait": FAKE_CLOCK,
    "tests/unit/session/test_sender.py::test_a_built_request_is_sent_once": FAKE_CLOCK,
    "tests/unit/session/test_sender.py::test_hand_built_or_copied_observe_is_rejected": FAKE_CLOCK,
    # F185: the hand-off's `replace` span reads the FakeClock the test advances by hand
    "tests/unit/session/test_task_handoff.py::test_replace_span_fields_and_budget": FAKE_CLOCK,
    "tests/unit/session/test_task_handoff.py::test_ack_timeout_stops_the_tree": FAKE_CLOCK,
    "tests/unit/session/test_task_handoff.py::test_failed_ups_stop_the_tree": FAKE_CLOCK,
    "tests/unit/session/test_task_handoff.py::"
    "test_a_client_without_task_cancelled_is_failed_closed": FAKE_CLOCK,
    "tests/unit/session/test_task_handoff.py::"
    "test_an_ack_for_another_seq_or_from_agt_session_is_ignored": FAKE_CLOCK,
    # F191: TaskApps tests read the rig's FakeClock, moved only by the fake sleep (apps_support.py)
    "tests/unit/session/test_task_apps.py::test_start_sends_once_without_waiting": FAKE_CLOCK,
    "tests/unit/session/test_task_apps.py::test_current_waits_at_most_300ms": FAKE_CLOCK,
    "tests/unit/session/test_task_apps.py::test_peer_without_apps_result_gets_no_request": FAKE_CLOCK,
    "tests/unit/session/test_task_apps.py::test_stop_ends_wait_and_blocks_send": FAKE_CLOCK,
    "tests/unit/session/test_task_apps.py::test_send_failure_keeps_task": FAKE_CLOCK,
    "tests/unit/session/test_task_apps.py::test_first_observe_not_delayed": FAKE_CLOCK,
}
Func = ast.FunctionDef | ast.AsyncFunctionDef


def _clock_names(tree: ast.Module) -> set[str]:
    """Local names bound by `from time import perf_counter [as pc]` anywhere in the module."""
    return {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "time"
        for alias in node.names
        if alias.name in CLOCKS
    }


def _reads_clock(node: ast.AST, names: set[str]) -> bool:
    """Any `<x>.time()` / `.monotonic()` / `.perf_counter()` (and `_ns`) call, whatever the receiver
    (`time`, `import time as t`, `loop.time()`), or a call to a name imported from `time`. A fake clock
    with these method names is flagged too: mark it or rename the method."""
    for c in ast.walk(node):
        if not isinstance(c, ast.Call):
            continue
        if isinstance(c.func, ast.Attribute) and c.func.attr in CLOCKS:
            return True
        if isinstance(c.func, ast.Name) and c.func.id in names:
            return True
    return False


def _is_timing_mark(node: ast.expr) -> bool:
    return ast.unparse(node) in {"pytest.mark.timing", "mark.timing"}


def _module_marked(tree: ast.Module) -> bool:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(ast.unparse(t) == "pytestmark" for t in node.targets):
            value = node.value
            items = value.elts if isinstance(value, ast.List | ast.Tuple) else [value]
            if any(_is_timing_mark(item) for item in items):
                return True
    return False


def _top(tree: ast.Module) -> dict[str, Func]:
    return {n.name: n for n in tree.body if isinstance(n, Func)}


def reaching(tree: ast.Module) -> set[str]:
    """Module-level functions that read a clock themselves or through other module-level functions."""
    top = _top(tree)
    names = _clock_names(tree)
    reach = {name for name, n in top.items() if _reads_clock(n, names)}
    grew = True
    while grew:
        grew = False
        for name, n in top.items():
            called = {
                c.func.id for c in ast.walk(n) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
            }
            if name not in reach and called & reach:
                reach.add(name)
                grew = True
    return reach


def unmarked(source: str, rel: str) -> list[str]:
    tree = ast.parse(source)
    if _module_marked(tree):
        return []
    top, reach = _top(tree), reaching(tree)
    return [
        f"{rel}::{name}: reads a wall clock without @pytest.mark.timing. Fix: mark it so it runs in the "
        "serial pass (ADR 0029), or add it to EXEMPT if it asserts no upper bound on real time"
        for name, n in top.items()
        if name.startswith("test")
        and name in reach
        and not any(_is_timing_mark(d) for d in n.decorator_list)
        and f"{rel}::{name}" not in EXEMPT
    ]


def test_every_wall_clock_test_is_marked_timing() -> None:
    found = []
    for path in sorted((ROOT / "tests").rglob("test_*.py")):
        rel = path.relative_to(ROOT).as_posix()
        found += unmarked(path.read_text(encoding="utf-8"), rel)
    assert found == []


def test_an_unmarked_wall_clock_test_is_caught() -> None:
    source = (
        "import asyncio\nimport time\nimport time as t\nimport pytest\n"
        "from time import perf_counter\nfrom time import monotonic_ns as mono\n\n"
        "def _took():\n    return time.perf_counter()\n\n"
        "def test_direct():\n    assert time.monotonic()\n\n"
        "def test_via_helper():\n    assert _took()\n\n"
        "def test_loop_time():\n    assert asyncio.new_event_loop().time()\n\n"
        "async def test_running_loop_time():\n"
        "    loop = asyncio.get_running_loop()\n    assert loop.time()\n\n"
        "def test_from_import():\n    assert perf_counter()\n\n"
        "def test_from_import_alias():\n    assert mono()\n\n"
        "def test_module_alias():\n    assert t.time()\n\n"
        "def test_ns_variants():\n    assert time.perf_counter_ns() + time.time_ns()\n\n"
        "@pytest.mark.timing\ndef test_marked():\n    assert time.perf_counter()\n\n"
        "def test_no_clock():\n    assert True\n"
    )
    found = unmarked(source, "tests/x.py")
    assert [f.split(":")[2] for f in found] == [
        "test_direct", "test_via_helper", "test_loop_time", "test_running_loop_time", "test_from_import",
        "test_from_import_alias", "test_module_alias", "test_ns_variants",
    ]  # fmt: skip
    assert unmarked("import pytest, time\npytestmark = pytest.mark.timing\n" + source, "tests/x.py") == []


def test_every_exemption_is_still_needed() -> None:
    """Each EXEMPT test still exists and still reads a clock; otherwise drop its entry."""
    for entry in EXEMPT:
        rel, name = entry.split("::")
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        assert name in _top(tree) and name in reaching(tree), entry
