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


# Security review MEDIUM 1: every construction under hc/ wires the run's switch (or its stopped callable).
WIRED = {
    "Session": "stop",
    "build_session": "stop",
    "Link": "switch",
    "Dispatcher": "stopped",
    "Inbox": "stopped",
}
POSITIONAL = {"Link": 3}  # Link(cfg, app, handler, switch)


def _name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    return func.attr if isinstance(func, ast.Attribute) else ""


def _none(value: ast.expr) -> bool:
    return isinstance(value, ast.Constant) and value.value is None


def unwired(root: Path) -> list[str]:
    found = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or _name(node.func) not in WIRED:
                continue
            name = _name(node.func)
            by_keyword = any(k.arg == WIRED[name] and not _none(k.value) for k in node.keywords)
            index = POSITIONAL.get(name)
            by_position = index is not None and len(node.args) > index and not _none(node.args[index])
            if not (by_keyword or by_position):
                found.append(f"{rel}:{node.lineno} {name}(...) must pass {WIRED[name]}= (the run's switch)")
    return found


def test_every_construction_wires_the_runs_switch() -> None:
    assert unwired(HC) == []


def test_the_wiring_guardrail_catches_a_missing_or_none_switch(tmp_path: Path) -> None:
    (tmp_path / "x.py").write_text(
        "def f(t, g, cfg, h, sw):\n"
        "    Session(target=t)\n"
        "    build_session(target=t, stop=None)\n"
        "    Link(cfg, 'a', h)\n"
        "    Dispatcher(g, emit=print)\n"
        "    observe_once.Inbox()\n"
        "    Link(cfg, 'a', h, sw)\n"
        "    Inbox(stopped=sw.is_stopped)\n"
    )
    assert [v.split(" ")[1] for v in unwired(tmp_path)] == [
        "Session(...)",
        "build_session(...)",
        "Link(...)",
        "Dispatcher(...)",
        "Inbox(...)",
    ]
