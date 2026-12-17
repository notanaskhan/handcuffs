"""F036 guardrails: Live is produced in one place and armed from one place (docs/sprints/F036.md § 5 G7,
Rev 2).

Each check takes the brain/hc root (or a planted copy) and returns problems, each with fix-it text.
- `Mode.LIVE` is *produced* only in session/session.py `Session.begin_turn`. Anywhere else it may only be an
  operand of a comparison (`is`, `is not`, `==`, `!=`, `in`). Forbidden elsewhere: a `mode=Mode.LIVE` keyword,
  an assignment, `replace(..., mode=Mode.LIVE)`, a positional argument, `Mode("live")`, `Mode["LIVE"]`,
  `getattr(Mode, "LIVE")`.
- `LiveState.begin` is called only by session/live_arm.py `_arm`; LiveState's flag `_on` is set True only in
  `LiveState.begin` (and stored only inside LiveState).
- `add_stop_hook(` is called only by session/live_arm.py `LiveRun.install`.
"""

import ast
from pathlib import Path

from guardrails.action_ast import scope_key, scopes

LIVE_SITE = ("session/session.py", "Session.begin_turn")
BEGIN_SITE = ("session/live_arm.py", "_arm")
HOOK_SITE = ("session/live_arm.py", "LiveRun.install")
LIVE_MODULE = "session/live.py"
FIX_MODE = (
    "Fix: only Session.begin_turn produces Mode.LIVE, from the run's LiveState (F036); elsewhere compare only"
)
FIX_BEGIN = "Fix: LiveState is armed only by hc/session/live_arm.py _arm after the arm handshake (F036)"
FIX_HOOK = "Fix: the run's stop hook is installed only by LiveRun.install (F036)"


def _modules(root: Path) -> list[tuple[str, ast.AST]]:
    return [(p.relative_to(root).as_posix(), ast.parse(p.read_text(encoding="utf-8")))
            for p in sorted(root.rglob("*.py"))]  # fmt: skip


def _is_mode_live(node: ast.AST) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr == "LIVE" and isinstance(node.value, ast.Name)
            and node.value.id == "Mode")  # fmt: skip


def _compared(tree: ast.AST) -> set[int]:
    """ids of every node that is a direct operand of a comparison."""
    out: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            out.update(id(n) for n in (node.left, *node.comparators))
    return out


def _mode_name(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "Mode"


def mode_live_producers(root: Path) -> list[str]:
    out = []
    for rel, tree in _modules(root):
        where, compared = scopes(tree), _compared(tree)
        for node in ast.walk(tree):
            site = (rel, scope_key(*where.get(id(node), (None, None))))
            line = getattr(node, "lineno", 0)
            if _is_mode_live(node) and id(node) not in compared and site != LIVE_SITE:
                out.append(f"{rel}:{line} produces Mode.LIVE outside a comparison. {FIX_MODE}")
            elif isinstance(node, ast.Call) and _mode_name(node.func):
                out.append(f"{rel}:{line} builds a Mode by value (Mode(...)). {FIX_MODE}")
            elif isinstance(node, ast.Subscript) and _mode_name(node.value):
                out.append(f"{rel}:{line} looks up a Mode by name (Mode[...]). {FIX_MODE}")
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
                  and node.args and _mode_name(node.args[0])):  # fmt: skip
                out.append(f"{rel}:{line} reads a Mode member by name (getattr). {FIX_MODE}")
    return out


def begin_callers(root: Path) -> list[str]:
    out = []
    for rel, tree in _modules(root):
        if rel == LIVE_MODULE:
            continue
        where = scopes(tree)
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
            a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names
        }
        touches_live = "LiveState" in names or any(
            isinstance(n, ast.ImportFrom) and n.module in ("hc.session.live", "hc.session")
            and any(a.name in ("live", "LiveState") for a in n.names) for n in ast.walk(tree)
        )  # fmt: skip
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute):
                continue
            site = (rel, scope_key(*where.get(id(node), (None, None))))
            line = getattr(node, "lineno", 0)
            if node.attr == "begin" and touches_live and site != BEGIN_SITE:
                out.append(f"{rel}:{line} calls .begin( in a module that uses LiveState. {FIX_BEGIN}")
            if node.attr == "_on" and isinstance(node.ctx, ast.Store | ast.Del):
                out.append(f"{rel}:{line} stores `_on` outside LiveState. {FIX_BEGIN}")
            if node.attr == "add_stop_hook" and site != HOOK_SITE:
                out.append(f"{rel}:{line} adds a stop hook outside LiveRun.install. {FIX_HOOK}")
    return out


def flag_writes(root: Path) -> list[str]:
    """Inside session/live.py: `self._on = True` only in LiveState.begin; `_on` stored only in LiveState."""
    path = root / LIVE_MODULE
    if not path.is_file():
        return [f"{LIVE_MODULE} is missing (F036)"]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    where, out = scopes(tree), []
    for node in ast.walk(tree):
        targets = node.targets if isinstance(node, ast.Assign) else []
        for target in targets:
            if not (isinstance(target, ast.Attribute) and target.attr == "_on"):
                continue
            scope = scope_key(*where.get(id(node), (None, None)))
            on = not (isinstance(node.value, ast.Constant) and node.value.value is False)
            if not scope.startswith("LiveState."):
                out.append(f"{LIVE_MODULE}:{node.lineno} stores `_on` outside LiveState. {FIX_BEGIN}")
            elif on and scope != "LiveState.begin":
                out.append(f"{LIVE_MODULE}:{node.lineno} sets `_on` to something other than False outside "
                           f"LiveState.begin. {FIX_BEGIN}")  # fmt: skip
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "setattr":
            out.append(f"{LIVE_MODULE}:{node.lineno} calls setattr. {FIX_BEGIN}")
    return out


LIVE_STORE = "self.ctx = replace(self.ctx, mode=Mode.LIVE)"
LIVE_GUARD = "self._live() is True"
FIX_STORE = (
    "Fix: Session.begin_turn's only ctx store is `self.ctx = replace(self.ctx, mode=Mode.LIVE)` directly "
    "under `if self._live() is True:` (F036; the F048 FED_STORE_SITES exception covers nothing else)"
)


def begin_turn_store(root: Path) -> list[str]:
    """Evaluator MEDIUM 3: pin the F048 exception. In Session.begin_turn, exactly one store to `self.ctx`,
    exactly `self.ctx = replace(self.ctx, mode=Mode.LIVE)`, as the only statement of
    `if self._live() is True:`."""
    rel = LIVE_SITE[0]
    path = root / rel
    if not path.is_file():
        return [f"{rel} is missing (F036)"]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    func = next(
        (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "begin_turn"), None
    )
    if func is None:
        return [f"{rel}: Session.begin_turn is missing. {FIX_STORE}"]
    parents = {id(child): node for node in ast.walk(func) for child in ast.iter_child_nodes(node)}
    stores = [n for n in ast.walk(func) if isinstance(n, ast.Attribute) and n.attr == "ctx"
              and isinstance(n.ctx, ast.Store | ast.Del)]  # fmt: skip
    setters = [n for n in ast.walk(func) if isinstance(n, ast.Call) and "setattr" in ast.unparse(n.func)]
    if len(stores) != 1 or setters:
        return [
            f"{rel}: Session.begin_turn stores ctx {len(stores)} times (setattr: {len(setters)}). {FIX_STORE}"
        ]
    assign = parents.get(id(stores[0]))
    guard = parents.get(id(assign)) if assign is not None else None
    ok = (
        isinstance(assign, ast.Assign) and ast.unparse(assign) == LIVE_STORE
        and isinstance(guard, ast.If) and ast.unparse(guard.test) == LIVE_GUARD
        and guard.body == [assign] and not guard.orelse
    )  # fmt: skip
    return (
        []
        if ok
        else [f"{rel}:{stores[0].lineno}: Session.begin_turn's ctx store is not the Live one. {FIX_STORE}"]
    )


LANGUAGE_FIX = (
    "Fix: Session._turn_language's only ctx store is `self.ctx = replace(self.ctx, ui_language=...)` with "
    "ui_language as its one keyword (F179 (b); it may never drop Private mode, labels or arm Live)"
)


def language_store(root: Path) -> list[str]:
    """F179 (b): the second registered ctx store (FED_STORE_SITES). In Session._turn_language exactly one
    store to `self.ctx`, a `replace(self.ctx, ...)` call whose only keyword is `ui_language`."""
    rel = LIVE_SITE[0]
    path = root / rel
    if not path.is_file():
        return [f"{rel} is missing (F179)"]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    func = next(
        (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_turn_language"), None
    )
    if func is None:
        return [f"{rel}: Session._turn_language is missing. {LANGUAGE_FIX}"]
    kinds = (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)
    stores = [n for n in ast.walk(func) if isinstance(n, kinds)
              and any(isinstance(t, ast.Attribute) and t.attr == "ctx" for t in _targets(n))]  # fmt: skip
    setters = [n for n in ast.walk(func) if isinstance(n, ast.Call) and "setattr" in ast.unparse(n.func)]
    if len(stores) != 1 or setters:
        return [f"{rel}: Session._turn_language stores ctx {len(stores)} times. {LANGUAGE_FIX}"]
    value = getattr(stores[0], "value", None)
    ok = (
        isinstance(value, ast.Call) and ast.unparse(value.func) == "replace"
        and [ast.unparse(a) for a in value.args] == ["self.ctx"]
        and [k.arg for k in value.keywords] == ["ui_language"]
    )  # fmt: skip
    return [] if ok else [f"{rel}:{stores[0].lineno}: Session._turn_language stores more. {LANGUAGE_FIX}"]


def _targets(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, ast.Assign | ast.Delete):
        return list(node.targets)
    return [node.target] if isinstance(node, ast.AugAssign | ast.AnnAssign) else []


def all_problems(root: Path) -> list[str]:
    return (
        mode_live_producers(root) + begin_callers(root) + flag_writes(root) + begin_turn_store(root)
        + language_store(root)
    )  # fmt: skip
