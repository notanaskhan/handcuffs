"""What the gate is fed, and where Python may live (F048 Rev 3: security review MEDIUM 2, LOW d).

- `check_stores(module, tree)`: stores to `.gate`, `.ctx` or `.decide` happen only in `Session.__init__`.
  Nothing stores to a class attribute of Gate, GateContext, Dispatcher, Session or TicketIssuer.
  `setattr` / `object.__setattr__` (and the delattr forms) take `self` as the target, or a listed
  SETATTR_SITES entry.
- `check_entry_feed(session_tree)`: each registered Session entry passes the dispatcher its own parameters,
  unmodified and positional, with `self.ctx` itself last.
- `stray_python(repo)`: no `*.py` file outside brain/hc, bench, tools, tests, spikes and protocol, so no
  module escapes the scans. `.git`, `.venv`, caches, `.build` and `.claude/worktrees` are skipped.
"""

import ast
import os
from pathlib import Path

from guardrails.action_ast import dotted, name_of, scope_key, scopes
from guardrails.action_paths import FED, GUARDED_CLASSES, PATHS, ROOTS, SESSION, SETATTR_SITES

FIX = "Fix: feed the gate only through Session.__init__'s context (tests/guardrails/action_paths.py, F048)"
SETTERS = frozenset({"setattr", "delattr", "__setattr__", "__delattr__"})
PY_HOMES = (*ROOTS, "tests", "spikes", "protocol")
SKIP_DIRS = frozenset(
    {".git", ".venv", "__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache", ".build"}
)


def check_stores(module: str, tree: ast.AST) -> list[str]:
    where, out = scopes(tree), []
    for node in ast.walk(tree):
        scope = scope_key(*where.get(id(node), (None, None)))
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store | ast.Del):
            if node.attr in FED and (module, scope) != (SESSION, "Session.__init__"):
                out.append(f"{module}:{node.lineno}: {scope} stores `{dotted(node)}`: only Session.__init__ "
                           f"sets the gate and its context. {FIX}")  # fmt: skip
            if isinstance(node.value, ast.Name) and node.value.id in GUARDED_CLASSES:
                out.append(f"{module}:{node.lineno}: {scope} stores class attribute `{dotted(node)}`. {FIX}")
        if isinstance(node, ast.Call) and name_of(node.func) in SETTERS:
            target = _target(node)
            if target is None or (isinstance(target, ast.Name) and target.id == "self"):
                continue  # `self`, or super() inside a class's own __setattr__
            shown = ast.unparse(target)
            if (module, scope, shown) not in SETATTR_SITES:
                out.append(f"{module}:{node.lineno}: {scope} calls {name_of(node.func)}({shown}, ...): only "
                           f"`self` (or a SETATTR_SITES entry with a reason). {FIX}")  # fmt: skip
    return out


def _target(call: ast.Call) -> ast.AST | None:
    """The object a setter changes: setattr(x, ...) / object.__setattr__(x, ...) -> x;
    x.__setattr__(...) -> x; super().__setattr__(...) -> None (the instance itself)."""
    func = call.func
    if isinstance(func, ast.Name) or (
        isinstance(func, ast.Attribute) and dotted(func.value) in {"object", "type"}
    ):
        return call.args[0] if call.args else ast.Constant(None)
    assert isinstance(func, ast.Attribute)
    if isinstance(func.value, ast.Call) and name_of(func.value.func) == "super":
        return None
    return func.value


def _params(func: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    return [a.arg for a in [*func.args.posonlyargs, *func.args.args]]


def _stored(func: ast.AST, name: str) -> bool:
    return any(
        isinstance(n, ast.Name) and n.id == name and not isinstance(n.ctx, ast.Load) for n in ast.walk(func)
    )


def check_entry_feed(tree: ast.Module | None) -> list[str]:
    if tree is None:
        return [f"{SESSION}: missing. {FIX}"]
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
    out: list[str] = []
    for path in PATHS:
        module, qual = path.entry.split(":")
        cls_name, method = qual.split(".")
        cls = classes.get(cls_name) if module == SESSION else None
        funcs = [
            f for f in (cls.body if cls else []) if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef)
        ]
        func = next((f for f in funcs if f.name == method), None)
        if func is None:
            continue  # check B reports a missing entry
        params = _params(func)[1:]
        for call in ast.walk(func):
            if not (isinstance(call, ast.Call) and name_of(call.func) == path.dispatcher_call):
                continue
            *given, last = call.args or [ast.Constant(None)]
            own = [isinstance(a, ast.Name) and a.id in params and not _stored(func, a.id) for a in given]
            if call.keywords or dotted(last) != "self.ctx" or not all(own):
                out.append(f"{module}:{call.lineno}: {qual} must pass .{path.dispatcher_call} its own "
                           f"parameters, unmodified, and `self.ctx` itself. {FIX}")  # fmt: skip
    return out


def stray_python(repo: Path) -> list[str]:
    out: list[str] = []
    for top, dirs, files in os.walk(repo):
        here = Path(top)
        kept = [d for d in dirs if d not in SKIP_DIRS]
        dirs[:] = sorted(d for d in kept if (here / d).relative_to(repo).as_posix() != ".claude/worktrees")
        for name in sorted(files):
            rel = (here / name).relative_to(repo).as_posix()
            if name.endswith(".py") and not any(rel.startswith(f"{home}/") for home in PY_HOMES):
                out.append(f"{rel}: Python outside the scanned trees ({', '.join(PY_HOMES)}). Fix: move it "
                           "there, or add its tree to ROOTS in tests/guardrails/action_paths.py")  # fmt: skip
    return out
