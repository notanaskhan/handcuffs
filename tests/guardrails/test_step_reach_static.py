"""F051-2 guardrail (docs/sprints/F050.md § 3, § 11.10; mutants M16 and the cache ban): no reachability result
is kept across steps in the brain's session and act code.

- No attribute, class attribute or module global whose name contains `reach` is assigned in `hc/session/` or
  `hc/act/`, except `self.unreachable` (the terminal code `run_turn` reads; reset every turn) and UPPER_CASE
  constants.
- `StepCheck` keeps nothing after its call: none of its methods but `__init__` assigns to `self`.
- `functools.cache`, `lru_cache` and `cached_property` are not used there (import, attribute or decorator).
Each scan is a pure function over source text, with a planted test.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCANNED = [ROOT / "brain/hc/session", ROOT / "brain/hc/act"]
ALLOWED_ATTRS = frozenset({"unreachable"})
BANNED = frozenset({"cache", "lru_cache", "cached_property"})
# Pure text helpers of the confirm card (F043): per-character escapes and column widths, keyed only by their
# argument. Nothing about the app or a step can be cached there.
ALLOWED_CACHE = {"confirm_render.py": 2}
FIX = "Fix: every step observes afresh (F051, ADR 0038); keep no reach result or observation between steps"


def _targets(node: ast.AST) -> list[ast.expr]:
    if isinstance(node, ast.Assign):
        return list(node.targets)
    if isinstance(node, ast.AnnAssign | ast.AugAssign):
        return [node.target]
    return []


def reach_violations(source: str, name: str) -> list[str]:
    tree = ast.parse(source)
    found: list[str] = []
    for node in ast.walk(tree):
        for target in _targets(node):
            attr = target.attr if isinstance(target, ast.Attribute) else ""
            if "reach" in attr.lower() and attr not in ALLOWED_ATTRS:
                found.append(f"{name}:{node.lineno} self.{attr}")
    for node in tree.body:
        for target in _targets(node):
            if isinstance(target, ast.Name) and "reach" in target.id.lower() and not target.id.isupper():
                found.append(f"{name}:{node.lineno} global {target.id}")
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        for node in cls.body:
            for target in _targets(node):
                if isinstance(target, ast.Name) and "reach" in target.id.lower() and not target.id.isupper():
                    found.append(f"{name}:{node.lineno} {cls.name}.{target.id}")
    return found


def step_check_violations(source: str) -> list[str]:
    tree = ast.parse(source)
    found: list[str] = []
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "StepCheck"):
        for method in cls.body:
            if not isinstance(method, ast.FunctionDef | ast.AsyncFunctionDef) or method.name == "__init__":
                continue
            for node in ast.walk(method):
                for target in _targets(node):
                    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) \
                            and target.value.id == "self":  # fmt: skip
                        found.append(f"StepCheck.{method.name} assigns self.{target.attr}")
    return found


def cache_violations(source: str, name: str) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module == "functools":
            found += [f"{name}: from functools import {a.name}" for a in node.names if a.name in BANNED]
        if isinstance(node, ast.Attribute) and node.attr in BANNED:
            found.append(f"{name}:{node.lineno} .{node.attr}")
    return found


def _files() -> list[Path]:
    return [path for root in SCANNED for path in sorted(root.rglob("*.py"))]


def test_no_reach_result_is_kept() -> None:
    found = [v for p in _files() for v in reach_violations(p.read_text(encoding="utf-8"), p.name)]
    assert found == [], f"{found}. {FIX}"


def test_step_check_keeps_nothing() -> None:
    source = (ROOT / "brain/hc/session/step_check.py").read_text(encoding="utf-8")
    assert "class StepCheck" in source
    assert step_check_violations(source) == [], FIX


def test_no_functools_cache() -> None:
    found: list[str] = []
    for path in _files():
        hits = cache_violations(path.read_text(encoding="utf-8"), path.name)
        if len(hits) != ALLOWED_CACHE.get(path.name, 0):
            found += hits or [f"{path.name}: expected {ALLOWED_CACHE[path.name]} allow-listed caches"]
    assert found == [], f"{found}. {FIX}"


def test_planted_violations_are_caught() -> None:
    assert reach_violations("class S:\n    def f(self):\n        self.last_reach = 1\n", "s.py")
    assert reach_violations("reach_cache = {}\n", "s.py")
    assert reach_violations("class S:\n    reachable: bool = True\n", "s.py")
    allowed = "REACH_CODES = ()\nclass S:\n    def f(self):\n        self.unreachable = 'x'\n"
    assert not reach_violations(allowed, "s.py")
    planted = "class StepCheck:\n    def __init__(self):\n        self.observe = None\n" \
              "    async def run(self, body):\n        self.last = body\n"  # fmt: skip
    assert step_check_violations(planted) == ["StepCheck.run assigns self.last"]
    assert cache_violations("from functools import lru_cache\n", "s.py")
    assert cache_violations("import functools\n@functools.cache\ndef f(): ...\n", "s.py")
    assert cache_violations("import functools as ft\nx = ft.cached_property\n", "s.py")
