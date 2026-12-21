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
- Wire, feed and codec (Rev 3/4): socket-level sends and writer calls are allowed only in the server
  (check_wire); the gate's inputs are pinned (action_feed); and so are codec internals, wire validators and
  the resolver load (action_codec).

This guardrail is a tripwire, not a sandbox. It catches the ordinary ways a new path could skip the gate,
and it says how to register a real one. It does not stop determined code. The real defence is the runtime
ticket chain (only a gate-recorded decision can be ticketed) plus F049's client-side ticket verification.
Known limits:
- Edits inside safety/gate.py itself, such as a decorator on `decide`, are for gate review; this scan does
  not judge the gate's own body.
- Computed names, getattr with a computed string, aliasing through containers and runtime-loaded code are
  not traced.
- `dataclasses.replace` / `model_copy` on an Action are not traced.
- A nested def is charged to its outermost enclosing function, so a closure inside a registered caller
  counts as that caller.
"""

import ast
import functools
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from guardrails.action_agent_sites import AGENT_SITES
from guardrails.action_ast import dotted, scope_key
from guardrails.action_ast import literal as _literal
from guardrails.action_ast import name_of as _name
from guardrails.action_ast import scopes as _scopes
from guardrails.action_chain import check_chain
from guardrails.action_codec import check_codec, check_resolver
from guardrails.action_feed import check_entry_feed, check_stores, stray_python  # noqa: F401  (re-export)
from guardrails.action_paths import (
    AGENT,
    AGENT_CALLEES,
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
    SELF_OK,
    SESSION,
    SOCKET_READERS,
    SOURCES,
    WRITE_SITES,
    WRITERS,
)

TRACKED = frozenset({"Act", "ActBody", "_act_from_ticket", "Dispatcher", "dispatch", "dispatch_confirmed",
                     "submit", "submit_confirmed", "ConfirmedDecision", "BringForward",
                     "BringForwardBody", "parse", "Message"})  # fmt: skip
# Rev 3 MEDIUM 1 and Rev 4 item 1: client writer and socket-level sends.
WIRE_IO = frozenset({"write", "drain", "writelines", "send", "sendall", "sendmsg", "sendto", "sendfile",
                     "sock_sendall", "sock_sendfile", "writev", "pwrite", "get_extra_info"})  # fmt: skip
NAME_SKIP = frozenset({"send"})  # a bare `send` is a sender callable passed around, not a socket method
BUILDERS = frozenset({"Action", "to_action"})  # tracked as calls only: `Action` is named widely in checks
REFLECT = frozenset({"getattr", "methodcaller", "attrgetter", "__getattribute__"})
ENTRY_CALLS = frozenset({"dispatch", "dispatch_confirmed"})


@dataclass(frozen=True)
class Use:
    module: str
    line: int
    scope: str
    cls: str | None
    name: str
    kind: str  # "call", "ref" (a load or store that hands it out), "alias" (a renaming import), "reflect"
    chain: str = ""  # the receiver chain, e.g. "self.submit" ("?" for a computed base)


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


def _reflected(node: ast.AST) -> Iterator[str]:
    """String literals naming an attribute: getattr(x, "<lit>"), methodcaller/attrgetter("<lit>", ...),
    object.__getattribute__(x, "<lit>"), x.__getattribute__("<lit>") and vars(x)["<lit>"]. Bare string
    constants elsewhere are data (Rev 2 item 6)."""
    if isinstance(node, ast.Call) and _name(node.func) in REFLECT:
        func = node.func
        unbound = isinstance(func, ast.Attribute) and dotted(func.value) in {"object", "type"}
        if _name(func) == "getattr" or (_name(func) == "__getattribute__" and unbound):
            args = node.args[1:2]
        elif _name(func) == "__getattribute__":
            args = node.args[:1]
        else:
            args = node.args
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
    watched = TRACKED | PRIVATE.keys() | WIRE_IO | {"_act_from_ticket", "issue"}
    out: list[Use] = []

    def add(node: ast.AST, name: str, kind: str) -> None:
        cls, func = scopes.get(id(node), (None, None))
        chain = dotted(node) if isinstance(node, ast.Name | ast.Attribute) else name
        out.append(Use(module, getattr(node, "lineno", 0), scope_key(cls, func), cls, name, kind, chain))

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
        if isinstance(node, ast.Name) and name in NAME_SKIP:
            continue
        if name in watched or (name in BUILDERS and kind == "call"):
            add(node, name, kind)
    return out


def _allowed(use: Use) -> bool:
    """Check C: the registry allows this use of a tracked or builder name."""
    where = f"{use.module}:{use.scope}"
    if use.name in DEFINERS.get(use.module, frozenset()) and use.kind != "reflect":
        return True
    if use.kind != "reflect" and (use.module, use.scope, use.chain) in NOT_PATHS:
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
            or use.name in WIRE_IO
            or (use.name == "_act_from_ticket" and use.kind != "alias")
        ):
            continue  # judged by check A
        if not _allowed(use):
            out.append(f"{use.module}:{use.line}: {use.scope} uses `{use.chain}` ({use.kind}), an act-path "
                       f"name, outside the registry. {FIX}: PATHS with a runtime driver, SOURCES, or "
                       "NOT_PATHS with a reason")  # fmt: skip
    return out


def check_wire(found: list[Use]) -> list[str]:
    """Rev 3 MEDIUM 1: only the server's own send paths write to or drain a client writer."""
    out = []
    for use in found:
        if use.name not in WIRE_IO:
            continue
        if use.name == "get_extra_info":
            ok = use.kind != "reflect" and use.module in SOCKET_READERS
        else:
            ok = use.kind != "reflect" and (
                (use.module, use.scope) in WRITERS or (use.module, use.scope, use.chain) in WRITE_SITES
            )
        if not ok:
            out.append(f"{use.module}:{use.line}: {use.scope} uses `{use.chain}` ({use.kind}): only "
                       "BrainServer.send/_reply/_shut write wire frames, so an act can't skip the "
                       "dispatcher. "
                       f"{FIX}: WRITE_SITES with a reason, for a stdout, tty or file write")  # fmt: skip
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
            ok = ok or (use.kind != "reflect" and use.name in SELF_OK and use.chain == f"self.{use.name}")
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
    """multi_agent: agent id literals other than agt_cli (Rev 2 item 4), and non-literal agent ids outside
    the listed sites (Rev 3 LOW c)."""
    scopes, out = _scopes(tree), []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        values: list[ast.expr] = []
        if _name(node.func) == "AgentId":
            values += node.args[:1]
        for kw in node.keywords:
            if (kw.arg == "agent" and _name(node.func) not in AGENT_CALLEES) or (
                kw.arg == "id" and _name(node.func) == "AgentRef"
            ):
                values.append(kw.value)
        scope = scope_key(*scopes.get(id(node), (None, None)))
        for value in values:
            lit = _literal(value)
            if lit is None and (module, scope) not in AGENT_SITES:
                shown = ast.unparse(value)
                out.append(f"{module}:{node.lineno}: {scope} passes agent `{shown}`: an agent id "
                           "from anywhere but a listed site could start a second acting agent (F123). Fix: "
                           "register the site in AGENT_SITES with a reason (the tests/guardrails/"
                           "action_paths.py registry; kept in tests/guardrails/"
                           "action_agent_sites.py)")  # fmt: skip
            elif lit is not None and lit != AGENT and (module, scope, lit) not in AGENT_ID_EXCEPTIONS:
                out.append(f"{module}:{node.lineno}: {scope} names agent {lit!r}: a second acting agent is "
                           "the FUTURE multi_agent path (F123). Fix: register it in tests/guardrails/"
                           "action_paths.py (PATHS, or AGENT_ID_EXCEPTIONS with a reason)")  # fmt: skip
    return out


@functools.lru_cache(maxsize=4096)
def _analyse(module: str, text: str) -> tuple[ast.Module, tuple[Use, ...], tuple[str, ...]]:
    """One file's tree, uses and per-file violations, cached by content (the meta tests rescan copies)."""
    tree = ast.parse(text, filename=module)
    found = check_subclasses(module, tree) + check_agents(module, tree) + check_stores(module, tree)
    found += check_codec(module, tree) + check_resolver(module, tree)
    return tree, tuple(uses(module, tree)), tuple(found)


def violations(repo: Path) -> list[str]:
    found: list[Use] = []
    out: list[str] = []
    trees: dict[str, ast.Module] = {}
    for root in ROOTS:
        base = repo / root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            module = path.relative_to(repo).as_posix()
            tree, file_uses, file_out = _analyse(module, path.read_text(encoding="utf-8"))
            if module in (DISPATCHER, SESSION):
                trees[module] = tree
            found += file_uses
            out += file_out
    out += check_chain(trees.get(DISPATCHER), found) + check_entry_feed(trees.get(SESSION))
    return out + check_private(found) + check_entries(found) + check_wire(found) + check_c(found)
