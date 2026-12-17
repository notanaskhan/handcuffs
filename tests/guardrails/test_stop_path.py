"""F034 guardrails: one stop path. `Stopped(` messages are built only in session/router.py, and
StopSwitch.stop (plus Session.halt, which it calls) is synchronous: nothing can interleave with a stop."""

import ast
from pathlib import Path

HC = Path(__file__).parents[2] / "brain/hc"
STOPPED_BUILDERS = {"session/router.py"}


def stopped_builders(root: Path) -> list[str]:
    found = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                func = node.func
                name = (
                    func.id
                    if isinstance(func, ast.Name)
                    else func.attr
                    if isinstance(func, ast.Attribute)
                    else ""
                )
                if name == "Stopped" and rel not in STOPPED_BUILDERS:
                    found.append(f"{rel}:{node.lineno} builds a Stopped message (only session/router.py may)")
    return found


def sync_methods(path: Path, cls: str, names: set[str]) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    bad = []
    seen = set()
    for node in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == cls):
        for fn in node.body:
            if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef) and fn.name in names:
                seen.add(fn.name)
                if isinstance(fn, ast.AsyncFunctionDef) or any(
                    isinstance(n, ast.Await | ast.AsyncFor | ast.AsyncWith | ast.Yield) for n in ast.walk(fn)
                ):
                    bad.append(f"{cls}.{fn.name} must stay synchronous (no await): a stop never interleaves")
    assert seen == names, f"{cls} lost {names - seen}"
    return bad


def test_stopped_is_built_only_by_the_router() -> None:
    assert stopped_builders(HC) == []


def test_the_guardrail_catches_another_builder(tmp_path: Path) -> None:
    (tmp_path / "cli").mkdir()
    (tmp_path / "cli/x.py").write_text("def f(b):\n    return Stopped(v=1, body=b)\n")
    (tmp_path / "session").mkdir()
    (tmp_path / "session/y.py").write_text(
        "import hc.wire.codec as c\ndef f(b):\n    return c.Stopped(body=b)\n"
    )
    assert len(stopped_builders(tmp_path)) == 2


def test_the_stop_and_the_halt_are_synchronous() -> None:
    assert (
        sync_methods(HC / "session/stop.py", "StopSwitch", {"stop", "track", "register", "register_queue"})
        == []
    )
    assert sync_methods(HC / "session/session.py", "Session", {"halt"}) == []
    assert sync_methods(HC / "session/confirm.py", "ConfirmQueue", {"cancel_all"}) == []


def test_the_sync_check_catches_an_await(tmp_path: Path) -> None:
    path = tmp_path / "s.py"
    path.write_text("class StopSwitch:\n    async def stop(self):\n        await x\n")
    assert sync_methods(path, "StopSwitch", {"stop"}) != []
