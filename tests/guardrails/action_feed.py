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
from guardrails.action_paths import (
    FED,
    FED_STORE_SITES,
    GUARDED_CLASSES,
    PATHS,
    ROOTS,
    SESSION,
    SETATTR_SITES,
)

FIX = "Fix: feed the gate only through Session.__init__'s context (tests/guardrails/action_paths.py, F048)"
SETTERS = frozenset({"setattr", "delattr", "__setattr__", "__delattr__"})
DICT_WRITES = frozenset({"update", "setdefault", "pop", "popitem", "clear", "__setitem__", "__delitem__"})
PY_HOMES = (*ROOTS, "tests", "spikes", "protocol")
SKIP_DIRS = frozenset(
    {".git", ".venv", "__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache", ".build"}
)


def _guarded_aliases(tree: ast.AST) -> set[str]:
    """Guarded class names as bound in this module: the names themselves plus any import alias."""
    bound = set(GUARDED_CLASSES)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            bound |= {a.asname for a in node.names if a.name in GUARDED_CLASSES and a.asname}
    return bound


def _class_object(node: ast.AST, guarded: set[str]) -> bool:
    """A guarded class written as a bare name or alias, as `x.Name`, or any `type(...)`."""
    if isinstance(node, ast.Name):
        return node.id in guarded
    if isinstance(node, ast.Attribute):
        return node.attr in GUARDED_CLASSES
    return isinstance(node, ast.Call) and name_of(node.func) == "type"


def _vars_call(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "vars"


def check_stores(module: str, tree: ast.AST) -> list[str]:
    where, out, guarded = scopes(tree), [], _guarded_aliases(tree)
    for node in ast.walk(tree):
        cls, func = where.get(id(node), (None, None))
        scope = scope_key(cls, func)
        at = f"{module}:{getattr(node, 'lineno', 0)}: {scope}"
        init = (module, scope) == (SESSION, "Session.__init__")
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store | ast.Del):
            if node.attr in FED and not init and (module, scope, node.attr) not in FED_STORE_SITES:
                out.append(f"{at} stores `{dotted(node)}`: only Session.__init__ sets the gate and its "
                           f"context. {FIX}")  # fmt: skip
            if _class_object(node.value, guarded):
                out.append(f"{at} stores class attribute `{ast.unparse(node)}`. {FIX}")
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.ctx, ast.Store | ast.Del)
            and _vars_call(node.value)
        ):
            out.append(f"{at} stores into `{ast.unparse(node.value)}`: an instance dict write. {FIX}")
        if not isinstance(node, ast.Call):
            continue
        if (
            isinstance(node.func, ast.Attribute)
            and _vars_call(node.func.value)
            and node.func.attr in DICT_WRITES
        ):
            out.append(f"{at} calls `{ast.unparse(node.func)}`: an instance dict write. {FIX}")
        if name_of(node.func) not in SETTERS:
            continue
        target, attr = _target(node), _attr_name(node)
        if attr is not None and attr in FED and not init:
            out.append(
                f"{at} sets `{attr}` by name: only Session.__init__ sets the gate and its context. {FIX}"
            )
        if target is None or (isinstance(target, ast.Name) and target.id == "self"):
            if attr is None and cls in GUARDED_CLASSES:
                out.append(
                    f"{at} calls {name_of(node.func)} with a computed name on a {cls}: name the "
                    f"attribute (F048 Rev 4). {FIX}"
                )
            continue  # `self`, or super() inside a class's own __setattr__
        shown = ast.unparse(target)
        if (module, scope, shown) not in SETATTR_SITES:
            out.append(f"{at} calls {name_of(node.func)}({shown}, ...): only `self` (or a SETATTR_SITES "
                       "entry "
                       f"with a reason). {FIX}")  # fmt: skip
    return out


def _attr_name(call: ast.Call) -> str | None:
    """The literal attribute name a setter changes, or None when it is computed."""
    func = call.func
    unbound = isinstance(func, ast.Name) or (
        isinstance(func, ast.Attribute) and dotted(func.value) in {"object", "type"}
    )
    args = call.args[1:2] if unbound else call.args[:1]
    value = args[0] if args else None
    return value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else None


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
