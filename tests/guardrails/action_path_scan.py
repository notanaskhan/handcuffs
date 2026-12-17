"""AST scans for the action-path guardrail (F048), checked against the registry in action_paths.py.

`violations(repo)` scans brain/hc, bench and tools. It returns one `<path>:<line>: <what>. Fix: ...` line per
problem, in five groups:
- A, the act chain: `Act(` is built only in act/dispatcher.py's module-level `_act_from_ticket(ticket:
  GateTicket, ...)`. That function is called only in `Dispatcher._ready`, with the name bound there from
  `self._tickets.issue(...)`. `_ready` is called only from `Dispatcher.dispatch`, with the decision that
  `await self._gate.decide(...)` returned, and from `Dispatcher.dispatch_confirmed`, with its parameter
  annotated and type-checked as `ConfirmedDecision`. `.issue(` is called only in `_ready`. Private dispatch
  attributes (PRIVATE) are touched only inside their owning class, and nothing subclasses Dispatcher or
  Session. Other Dispatcher parameters or methods (F034's `stopped`) are fine while they don't call `_ready`.
- B, entries and callers: the functions calling `.dispatch(` / `.dispatch_confirmed(` are exactly the
  registered entries, and every registered entry and caller exists and makes its call.
- C, unregistered producers: any reference to a tracked name (TRACKED, plus `Action(` / `to_action(` calls)
  in a module, scope or form the registry doesn't allow. Imports count only when they rename. Type
  annotations and bare string constants never count; literals in getattr, methodcaller, attrgetter or
  `vars(x)[...]` always do. Class- and module-level references are reported under `<class X>` / `<module>`.
- multi_agent: any agent id literal other than agt_cli, in `AgentId(...)`, `AgentRef(id=...)` or `agent=`.
Known limits (as the other AST guardrails): computed names, aliasing through containers, runtime-loaded
code, and `dataclasses.replace` / `model_copy` on an Action are not traced. A nested def is charged to its
outermost enclosing function, so a closure inside a registered caller counts as that caller.
"""

import ast
import functools
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from guardrails.action_chain import check_chain
from guardrails.action_paths import (
    AGENT,
    AGENT_ID_EXCEPTIONS,
    DEFINERS,
    DISPATCHER,
    FIX,
    NO_SUBCLASS,
    NOT_PATHS,
    PATHS,
    PRIVATE,
    PRIVATE_ALIASES,
    ROOTS,
    SOURCES,
)

TRACKED = frozenset({"Act", "ActBody", "_act_from_ticket", "Dispatcher", "dispatch", "dispatch_confirmed",
                     "submit", "submit_confirmed", "ConfirmedDecision", "BringForward",
                     "BringForwardBody"})  # fmt: skip
BUILDERS = frozenset({"Action", "to_action"})  # tracked as calls only: `Action` is named widely in checks
REFLECT = frozenset({"getattr", "methodcaller", "attrgetter"})
ENTRY_CALLS = frozenset({"dispatch", "dispatch_confirmed"})


@dataclass(frozen=True)
class Use:
    module: str
    line: int
    scope: str
    cls: str | None
    name: str
    kind: str  # "call", "ref" (a load or store that hands it out), "alias" (a renaming import), "reflect"


def _scopes(tree: ast.AST) -> dict[int, tuple[str | None, str | None]]:
    """id(node) -> (enclosing class, outermost enclosing function in that class) for every node."""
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


def scope_key(cls: str | None, func: str | None) -> str:
    if func is not None:
        return f"{cls}.{func}" if cls else func
    return f"<class {cls}>" if cls else "<module>"


def _annotation_ids(tree: ast.AST) -> set[int]:
    roots: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.arg) and node.annotation is not None:
            roots.append(node.annotation)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.returns is not None:
            roots.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            roots.append(node.annotation)
    return {id(n) for root in roots for n in ast.walk(root)}


def _name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _literal(node: ast.AST) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _reflected(node: ast.AST) -> Iterator[str]:
    """String literals naming an attribute: getattr(x, "<lit>"), methodcaller/attrgetter("<lit>", ...),
    and vars(x)["<lit>"]. Bare string constants elsewhere are data (Rev 2 item 6)."""
    if isinstance(node, ast.Call) and _name(node.func) in REFLECT:
        args = node.args[1:2] if _name(node.func) == "getattr" else node.args
        for arg in args:
            lit = _literal(arg)
            if lit is not None:
                yield from (part for part in lit.split(".") if part)
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Call)
        and _name(node.value.func) == "vars"
    ):
        lit = _literal(node.slice)
        if lit is not None:
            yield lit


def uses(module: str, tree: ast.AST) -> list[Use]:
    """Every use of a tracked, builder or private name in one module."""
    scopes, notes = _scopes(tree), _annotation_ids(tree)
    calls = {id(n.func): n for n in ast.walk(tree) if isinstance(n, ast.Call)}
    watched = TRACKED | PRIVATE.keys() | {"_act_from_ticket", "issue"}
    out: list[Use] = []

    def add(node: ast.AST, name: str, kind: str) -> None:
        cls, func = scopes.get(id(node), (None, None))
        out.append(Use(module, getattr(node, "lineno", 0), scope_key(cls, func), cls, name, kind))

    for node in ast.walk(tree):
        if id(node) in notes:
            continue
        for lit in _reflected(node):
            if lit in watched | BUILDERS:
                add(node, lit, "reflect")
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                renamed = alias.name in watched | BUILDERS and (alias.asname or alias.name) != alias.name
                if renamed or alias.name == "_act_from_ticket":
                    add(node, alias.name, "alias")
            continue
        name = _name(node) if isinstance(node, ast.Name | ast.Attribute) else None
        if name is None:
            continue
        kind = "call" if id(node) in calls else "ref"
        if name in watched or (name in BUILDERS and kind == "call"):
            add(node, name, kind)
    return out


def _allowed(use: Use) -> bool:
    """Check C: the registry allows this use of a tracked or builder name."""
    where = f"{use.module}:{use.scope}"
    if use.name in DEFINERS.get(use.module, frozenset()) and use.kind != "reflect":
        return True
    if (use.module, use.scope, use.name) in NOT_PATHS:
        return True
    if use.kind != "call":
        return False
    if use.name in SOURCES.get(where, frozenset()):
        return True
    for path in PATHS:
        if path.entry == where and use.name == path.dispatcher_call:
            return True
        if where in path.callers and use.name == path.method:
            return True
    return False


def check_c(found: list[Use]) -> list[str]:
    out = []
    for use in found:
        if (
            use.name in PRIVATE
            or use.name == "issue"
            or (use.name == "_act_from_ticket" and use.kind != "alias")
        ):
            continue  # judged by check A
        if not _allowed(use):
            out.append(f"{use.module}:{use.line}: {use.scope} uses `{use.name}` ({use.kind}), an act-path "
                       f"name, outside the registry. {FIX}: PATHS with a runtime driver, SOURCES, or "
                       "NOT_PATHS with a reason")  # fmt: skip
    return out


def check_private(found: list[Use]) -> list[str]:
    """Check A, tree-wide part: private dispatch attributes and `_act_from_ticket` stay with their owner."""
    out = []
    for use in found:
        if use.name == "_act_from_ticket":
            ok = use.module == DISPATCHER and use.scope == "Dispatcher._ready" and use.kind == "call"
        elif use.name in PRIVATE:
            owner, cls = PRIVATE[use.name]
            ok = use.kind != "reflect" and use.module == owner and use.cls == cls
            ok = ok or (use.module, use.scope, use.name) in PRIVATE_ALIASES
        else:
            continue
        if not ok:
            out.append(f"{use.module}:{use.line}: {use.scope} touches `{use.name}` ({use.kind}) outside its "
                       "owning class: only the dispatcher's own chain may (F048 check A). Fix: go through "
                       "a Session entry registered in tests/guardrails/action_paths.py")  # fmt: skip
    return out


def check_entries(found: list[Use]) -> list[str]:
    """Check B: dispatcher calls are exactly the registered entries; entries and callers make their call."""
    out = []
    called = {(f"{u.module}:{u.scope}", u.name) for u in found if u.kind == "call"}
    registered = {(p.entry, p.dispatcher_call) for p in PATHS}
    for use in found:
        if use.kind == "call" and use.name in ENTRY_CALLS and (f"{use.module}:{use.scope}", use.name) not in \
                registered:  # fmt: skip
            out.append(f"{use.module}:{use.line}: {use.scope} calls .{use.name}, an unregistered dispatcher "
                       f"entry. {FIX}")  # fmt: skip
    for path in PATHS:
        if (path.entry, path.dispatcher_call) not in called:
            out.append(f"{path.entry}: registered path `{path.name}` has no gate call (no "
                       f".{path.dispatcher_call}). {FIX}: fix or remove the stale entry")  # fmt: skip
        for caller in sorted(path.callers):
            if (caller, path.method) not in called:
                out.append(f"{caller}: registered caller of `{path.name}` never calls .{path.method}. {FIX}: "
                           "remove the stale caller")  # fmt: skip
    return out


def check_subclasses(module: str, tree: ast.AST) -> list[str]:
    return [f"{module}:{node.lineno}: class {node.name} subclasses {_name(base)}: no subclass may override "
            "the gate path (F048 check A). Fix: use a Session entry registered in "
            "tests/guardrails/action_paths.py"
            for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
            for base in node.bases if _name(base) in NO_SUBCLASS]  # fmt: skip


def check_agents(module: str, tree: ast.AST) -> list[str]:
    """multi_agent: agent id literals other than agt_cli (Rev 2 item 4)."""
    scopes, out = _scopes(tree), []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        lits: list[str | None] = []
        if _name(node.func) == "AgentId":
            lits += [_literal(a) for a in node.args[:1]]
        for kw in node.keywords:
            if kw.arg == "agent" or (kw.arg == "id" and _name(node.func) == "AgentRef"):
                lits.append(_literal(kw.value))
        scope = scope_key(*scopes.get(id(node), (None, None)))
        for lit in lits:
            if lit is not None and lit != AGENT and (module, scope, lit) not in AGENT_ID_EXCEPTIONS:
                out.append(f"{module}:{node.lineno}: {scope} names agent {lit!r}: a second acting agent is "
                           "the FUTURE multi_agent path (F123). Fix: register it in tests/guardrails/"
                           "action_paths.py (PATHS, or AGENT_ID_EXCEPTIONS with a reason)")  # fmt: skip
    return out


@functools.lru_cache(maxsize=4096)
def _analyse(module: str, text: str) -> tuple[ast.Module, tuple[Use, ...], tuple[str, ...]]:
    """One file's tree, uses and per-file violations, cached by content (the meta tests rescan copies)."""
    tree = ast.parse(text, filename=module)
    return tree, tuple(uses(module, tree)), tuple(check_subclasses(module, tree) + check_agents(module, tree))


def violations(repo: Path) -> list[str]:
    found: list[Use] = []
    out: list[str] = []
    dispatcher: ast.Module | None = None
    for root in ROOTS:
        base = repo / root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            module = path.relative_to(repo).as_posix()
            tree, file_uses, file_out = _analyse(module, path.read_text(encoding="utf-8"))
            if module == DISPATCHER:
                dispatcher = tree
            found += file_uses
            out += file_out
    out += check_chain(dispatcher, found)
    return out + check_private(found) + check_entries(found) + check_c(found)


def stray_python(repo: Path) -> list[str]:
    """Rev 3 LOW d: not built yet (red)."""
    return []
