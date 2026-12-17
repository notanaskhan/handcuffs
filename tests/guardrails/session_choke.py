"""Guardrail (F030 Rev 2 item 1, Rev 2.1, "Also"): `Session` is the one choke point to the dispatcher.

Under brain/hc:
- a call to `.dispatch(...)` or `.dispatch_confirmed(...)` may appear only in session/session.py, inside
  `Session.submit` / `Session.submit_confirmed` (each refuses unshown and unknown refs first); any other
  use of those attributes (a load that hands the bound method out, a store that swaps it) is refused
  everywhere, Session included (F030 security review LOW);
- `Dispatcher(...)` is built only in session/session.py, inside `Session.__init__`;
- under hc/session, `Gate(...)` is built only in session/session.py, inside `Session.__init__` (one Gate
  per session: the risk stage's turn memory lives on it, F045);
- `getattr(x, "<lit>")` naming dispatch, dispatch_confirmed, Dispatcher or Gate is refused everywhere
  outside act/dispatcher.py and safety/gate.py (a string lookup hides the caller).
Known limits (as the other AST guardrails): computed names and aliasing through containers are not traced.
"""

import ast
from pathlib import Path

SESSION = "session/session.py"
CALLS = {"dispatch": "submit", "dispatch_confirmed": "submit_confirmed"}
BUILT = {"Dispatcher": "__init__", "Gate": "__init__"}
DEFINERS = frozenset({"act/dispatcher.py", "safety/gate.py"})
HIDDEN = frozenset({*CALLS, *BUILT})


def _scopes(tree: ast.AST) -> dict[int, tuple[str | None, str | None]]:
    """id(node) -> (enclosing class, enclosing function) for every node."""
    out: dict[int, tuple[str | None, str | None]] = {}

    def walk(node: ast.AST, cls: str | None, func: str | None) -> None:
        for child in ast.iter_child_nodes(node):
            c, f = cls, func
            if isinstance(child, ast.ClassDef):
                c, f = child.name, None
            elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                f = child.name if func is None else func
            out[id(child)] = (c, f)
            walk(child, c, f)

    walk(tree, None, None)
    return out


def _called(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    if isinstance(node.func, ast.Name):
        return node.func.id
    return None


def violations(hc_root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(hc_root.rglob("*.py")):
        rel = path.relative_to(hc_root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        scopes = _scopes(tree)
        called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in CALLS:
                cls, func = scopes.get(id(node), (None, None))
                ok = rel == SESSION and cls == "Session" and func == CALLS[node.attr] and id(node) in called
                if not ok:  # a call elsewhere, or any load/store that hands the method out
                    found.append(f"{rel}:{node.lineno} uses .{node.attr}: only a call in "
                                 f"Session.{CALLS[node.attr]} may (F030)")  # fmt: skip
                continue
            if not isinstance(node, ast.Call):
                continue
            where = f"{rel}:{node.lineno}"
            cls, func = scopes.get(id(node), (None, None))
            name = _called(node)
            in_session = rel == SESSION and cls == "Session"
            if isinstance(node.func, ast.Attribute) and name in CALLS:
                continue  # judged above, as an attribute
            if name == "Dispatcher" and not (in_session and func == BUILT[name]):
                found.append(f"{where} builds a Dispatcher: only Session.__init__ may (F030)")
            elif name == "Gate" and rel.startswith("session/") and not (in_session and func == BUILT[name]):
                found.append(f"{where} builds a Gate under hc/session: only Session.__init__ may (F030)")
            elif (isinstance(node.func, ast.Name) and node.func.id == "getattr" and len(node.args) >= 2
                  and isinstance(node.args[1], ast.Constant) and node.args[1].value in HIDDEN
                  and rel not in DEFINERS):  # fmt: skip
                found.append(f"{where} getattr(..., {node.args[1].value!r}) hides a dispatcher call (F030)")
    return found
