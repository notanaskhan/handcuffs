"""F029 Rev 2.1: the known-apps table is static package data, never fetched or written at runtime.

Only hc/core/apps.py may name the file, and it reads it with importlib.resources and nothing else: no
open(), no writes, no network or file-replacing helpers."""

import ast
from pathlib import Path

HC = Path(__file__).parents[2] / "brain/hc"
DATA = "known_apps.json"
READER = "core/apps.py"
# `replace` is not listed: apps.py uses str.replace to escape names in messages.
WRITES = {"write_text", "write_bytes", "open", "urlopen", "urlretrieve", "unlink", "rename", "mkstemp",
          "dump", "touch", "chmod", "rmtree", "copy", "copyfile"}  # fmt: skip


def test_only_core_apps_names_the_table() -> None:
    named = sorted(p.relative_to(HC).as_posix() for p in HC.rglob("*.py") if DATA in p.read_text("utf-8"))
    assert named == [READER]


def test_the_reader_never_writes_or_fetches() -> None:
    tree = ast.parse((HC / READER).read_text(encoding="utf-8"))
    calls = {
        node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
    }
    assert not calls & WRITES, calls & WRITES
    modules = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    modules |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not {m for m in modules if m.split(".")[0] in {"urllib", "http", "socket", "httpx", "shutil"}}


def test_the_table_ships_in_the_package() -> None:
    assert (HC / "core/data" / DATA).is_file()
