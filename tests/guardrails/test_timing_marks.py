"""ADR 0029: `make test` runs the suite on pytest-xdist workers and the `timing` tests afterwards in a serial
pass, so a wall-clock budget never shares the CPU with the parallel workers. A test that reads a wall clock
(time.perf_counter / time.monotonic / time.time, in its own body or through a module-level helper) must
carry `@pytest.mark.timing` (or a module `pytestmark`), unless it is listed in LOWER_BOUND_ONLY."""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2]
CLOCKS = {"perf_counter", "monotonic", "time"}
# A lower bound ("at least the grace period") only gets easier under load, so these may run in parallel.
LOWER_BOUND_ONLY = {"tests/e2e/test_observe_cli.py::test_a_client_that_ignores_eof_still_gets_sigterm"}
Func = ast.FunctionDef | ast.AsyncFunctionDef


def _reads_clock(node: ast.AST) -> bool:
    return any(
        isinstance(c, ast.Call)
        and isinstance(c.func, ast.Attribute)
        and isinstance(c.func.value, ast.Name)
        and c.func.value.id == "time"
        and c.func.attr in CLOCKS
        for c in ast.walk(node)
    )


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


def unmarked(source: str, rel: str) -> list[str]:
    tree = ast.parse(source)
    if _module_marked(tree):
        return []
    top: dict[str, Func] = {n.name: n for n in tree.body if isinstance(n, Func)}
    reach = {name for name, n in top.items() if _reads_clock(n)}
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
    return [
        f"{rel}::{name}: reads a wall clock without @pytest.mark.timing. Fix: mark it so it runs in the "
        "serial pass (ADR 0029), or add it to LOWER_BOUND_ONLY if it only asserts a lower bound"
        for name, n in top.items()
        if name.startswith("test")
        and name in reach
        and not any(_is_timing_mark(d) for d in n.decorator_list)
        and f"{rel}::{name}" not in LOWER_BOUND_ONLY
    ]


def test_every_wall_clock_test_is_marked_timing() -> None:
    found = []
    for path in sorted((ROOT / "tests").rglob("test_*.py")):
        rel = path.relative_to(ROOT).as_posix()
        found += unmarked(path.read_text(encoding="utf-8"), rel)
    assert found == []


def test_an_unmarked_wall_clock_test_is_caught() -> None:
    source = (
        "import time\nimport pytest\n\n"
        "def _took():\n    return time.perf_counter()\n\n"
        "def test_direct():\n    assert time.monotonic()\n\n"
        "def test_via_helper():\n    assert _took()\n\n"
        "@pytest.mark.timing\ndef test_marked():\n    assert time.perf_counter()\n\n"
        "def test_no_clock():\n    assert True\n"
    )
    found = unmarked(source, "tests/x.py")
    assert [f.split(":")[2] for f in found] == ["test_direct", "test_via_helper"]
    assert unmarked("import pytest, time\npytestmark = pytest.mark.timing\n" + source, "tests/x.py") == []


def test_the_lower_bound_exemption_is_still_needed() -> None:
    for entry in LOWER_BOUND_ONLY:
        rel, name = entry.split("::")
        source = (ROOT / rel).read_text(encoding="utf-8")
        assert f"def {name}(" in source and "timing" not in source.split(f"def {name}(")[0].splitlines()[-2]
