"""F191 step 8 and Rev 1 R6 (static): app names never reach a model, a log or a span, and the catalog does
not reach the gate yet.

- `hc.prompts`, `hc.providers`, `hc.decide` and `hc.telemetry` never import `hc.core.catalog` or
  `hc.wire.apps` (nothing renders the catalog into a prompt: F193 keeps that rule).
- `hc.safety` never imports `hc.session.task_apps`. F192 replaced the "never `hc.core.catalog`" half on
  purpose (F191 R6): tests/guardrails/test_launch_static.py lets safety import the catalog value only.
- No `log.*`, `print` or `emit` call in `task_apps.py` passes a CatalogApp, a `.name` or `.apps`.
- Only `session/sender.py` builds an `apps` request (the Sender stays the one choke, D14).
"""

import ast
import shutil
from pathlib import Path

import pytest

HC = Path(__file__).parents[2] / "brain/hc"
NO_CATALOG = ("prompts", "providers", "decide", "telemetry")
CATALOG = frozenset({"hc.core.catalog", "hc.wire.apps"})
GATE_FREE = frozenset({"hc.session.task_apps"})
LOGGERS = frozenset({"debug", "info", "warning", "error", "exception", "critical", "print", "emit"})


def imported(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found |= {f"{node.module}.{a.name}" for a in node.names}
    return found


def leaks(root: Path, packages: tuple[str, ...], banned: frozenset[str]) -> list[str]:
    out = []
    for package in packages:
        for path in sorted((root / package).rglob("*.py")):
            hit = imported(path) & banned
            if hit:
                out.append(f"{path.relative_to(root)}: {sorted(hit)}")
    return out


def log_leaks(path: Path) -> list[str]:
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
        if name not in LOGGERS:
            continue
        for arg in [*node.args, *(k.value for k in node.keywords)]:
            for sub in ast.walk(arg):
                if isinstance(sub, ast.Attribute) and sub.attr in ("name", "apps", "bundle_id"):
                    out.append(f"{path.name}:{node.lineno} passes .{sub.attr}")
                if isinstance(sub, ast.Name) and sub.id in ("CatalogApp", "catalog", "app"):
                    out.append(f"{path.name}:{node.lineno} passes {sub.id}")
    return out


def apps_builders(root: Path) -> list[str]:
    out = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel in ("wire/codec.py", "session/sender.py"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Name | ast.Attribute):
                name = node.id if isinstance(node, ast.Name) else node.attr
                if name in ("Apps", "AppsBody"):
                    out.append(f"{rel}:{node.lineno} names {name}")
            if isinstance(node, ast.alias) and node.name in ("Apps", "AppsBody"):
                out.append(f"{rel} imports {node.name}")
    return out


def test_models_logs_and_spans_never_import_the_catalog() -> None:
    assert leaks(HC, NO_CATALOG, CATALOG) == []


def test_safety_does_not_import_task_apps() -> None:
    assert leaks(HC, ("safety",), GATE_FREE) == []


def test_task_apps_never_logs_names() -> None:
    assert (HC / "session/task_apps.py").is_file()
    assert log_leaks(HC / "session/task_apps.py") == []


def test_only_the_sender_builds_apps() -> None:
    assert apps_builders(HC) == []
    assert "def build_apps" in (HC / "session/sender.py").read_text(encoding="utf-8")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    copy = tmp_path / "hc"
    shutil.copytree(HC, copy, ignore=shutil.ignore_patterns("__pycache__"))
    return copy


@pytest.mark.parametrize(
    ("rel", "source", "check"),
    [
        ("prompts/x.py", "from hc.core.catalog import AppCatalog\n", "models"),
        ("providers/x.py", "import hc.wire.apps\n", "models"),
        ("telemetry/x.py", "from hc.core import catalog\n", "models"),
        ("safety/x.py", "from hc.session.task_apps import TaskApps\n", "safety"),
        ("session/task_apps.py", "log.warning('x %s', app.name)\n", "logs"),
        ("session/task_apps.py", "print(catalog)\n", "logs"),
        ("session/other.py", "from hc.wire.codec import Apps\n", "builders"),
    ],
)  # fmt: skip
def test_planted_leaks_are_caught(tree: Path, rel: str, source: str, check: str) -> None:
    path = tree / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write("\n" + source)
    found = {
        "models": lambda: leaks(tree, NO_CATALOG, CATALOG),
        "safety": lambda: leaks(tree, ("safety",), GATE_FREE),
        "logs": lambda: log_leaks(tree / "session/task_apps.py"),
        "builders": lambda: apps_builders(tree),
    }[check]()
    assert found != []
