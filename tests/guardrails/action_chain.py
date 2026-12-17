"""Check A of the action-path guardrail (F048): inside act/dispatcher.py, every act ends in a GateTicket.

The chain, checked on the AST:
1. `Act(` is called only in the module-level `_act_from_ticket`, whose first parameter is annotated
   `GateTicket`.
2. In `Dispatcher._ready`, the first argument of each `_act_from_ticket(...)` call is a name bound exactly
   once, by `= self._tickets.issue(...)`.
3. `.issue(` appears only there.
4. `self._ready(...)` is called only from `Dispatcher.dispatch` and `Dispatcher.dispatch_confirmed`:
   - in `dispatch`, its grant (second argument) is bound only by `= await self._gate.decide(...)`;
   - in `dispatch_confirmed`, the grant is the parameter annotated `ConfirmedDecision`, never reassigned,
     and checked with `type(grant) is not ConfirmedDecision`.
Extra parameters or methods (F034's `stopped`) are fine while they don't call `_ready` or build an act.
"""

import ast
from typing import Protocol

from guardrails.action_paths import DISPATCHER

FIX = (
    "Fix: keep every act on the dispatcher's ticket chain; a new path goes through a Session entry "
    "registered in tests/guardrails/action_paths.py (docs/sprints/F048.md check A)"
)
READY_CALLERS = {"Dispatcher.dispatch": "decide", "Dispatcher.dispatch_confirmed": "confirmed"}


class UseLike(Protocol):
    module: str
    line: int
    scope: str
    cls: str | None
    name: str
    kind: str


def _attr_chain(node: ast.AST) -> list[str]:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return parts[::-1]


def _method(cls: ast.ClassDef, name: str) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    found = [n for n in cls.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name == name]
    return found[0] if len(found) == 1 else None


def _stores(func: ast.AST, name: str) -> list[ast.AST]:
    """The value bound by each store of `name` in `func` (the store node itself when it isn't `name = v`)."""
    values: dict[int, ast.AST] = {}
    for node in ast.walk(func):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            values[id(node.targets[0])] = node.value
    out: list[ast.AST] = []
    for node in ast.walk(func):
        if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Store | ast.Del):
            out.append(values.get(id(node), node))
    return out


def _params(func: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, ast.arg]:
    a = func.args
    return {p.arg: p for p in [*a.posonlyargs, *a.args, *a.kwonlyargs, *filter(None, [a.vararg, a.kwarg])]}


def _calls(func: ast.AST, chain: list[str]) -> list[ast.Call]:
    return [n for n in ast.walk(func) if isinstance(n, ast.Call) and _attr_chain(n.func) == chain]


def _ready_body(ready: ast.AST) -> list[str]:
    out: list[str] = []
    calls = _calls(ready, ["_act_from_ticket"])
    if not calls:
        out.append(f"{DISPATCHER}: Dispatcher._ready builds no act from a ticket. {FIX}")
    for call in calls:
        arg = call.args[0] if call.args else None
        stores = _stores(ready, arg.id) if isinstance(arg, ast.Name) else []
        good = len(stores) == 1 and isinstance(stores[0], ast.Call)
        good = good and _attr_chain(stores[0].func) == ["self", "_tickets", "issue"]  # type: ignore[attr-defined]
        if not good or (isinstance(arg, ast.Name) and arg.id in _params(ready)):  # type: ignore[arg-type]
            out.append(f"{DISPATCHER}:{call.lineno}: _act_from_ticket gets a ticket not bound once from "
                       f"self._tickets.issue(...). {FIX}")  # fmt: skip
    return out


def _grant_ok(func: ast.FunctionDef | ast.AsyncFunctionDef, how: str, grant: ast.AST) -> bool:
    if not isinstance(grant, ast.Name):
        return False
    stores, params = _stores(func, grant.id), _params(func)
    if how == "decide":
        return bool(stores) and grant.id not in params and all(
            isinstance(v, ast.Await) and isinstance(v.value, ast.Call)
            and _attr_chain(v.value.func) == ["self", "_gate", "decide"] for v in stores)  # fmt: skip
    param = params.get(grant.id)
    annotated = param is not None and param.annotation is not None
    annotated = annotated and _attr_chain(param.annotation)[-1:] == ["ConfirmedDecision"]  # type: ignore[union-attr,arg-type]
    checked = any(
        isinstance(n, ast.Compare) and isinstance(n.ops[0], ast.IsNot) and isinstance(n.left, ast.Call)
        and _attr_chain(n.left.func) == ["type"] and len(n.left.args) == 1
        and isinstance(n.left.args[0], ast.Name) and n.left.args[0].id == grant.id
        and _attr_chain(n.comparators[0]) == ["ConfirmedDecision"]
        for n in ast.walk(func)
    )  # fmt: skip
    return annotated and checked and not stores


def _decide_feed(func: ast.FunctionDef | ast.AsyncFunctionDef | None) -> list[str]:
    """Rev 3 MEDIUM 2: `dispatch` decides on exactly its own (action, ctx) parameters, never replaced."""
    if func is None:
        return [f"{DISPATCHER}: no single Dispatcher.dispatch. {FIX}"]
    params = list(_params(func))[1:3]
    calls = _calls(func, ["self", "_gate", "decide"])
    out = [] if calls else [f"{DISPATCHER}: Dispatcher.dispatch never calls self._gate.decide. {FIX}"]
    for call in calls:
        names = [a.id for a in call.args if isinstance(a, ast.Name)]
        stored = any(_stores(func, name) for name in params)
        if call.keywords or names != params or len(call.args) != 2 or stored:
            out.append(
                f"{DISPATCHER}:{call.lineno}: Dispatcher.dispatch must call exactly "
                f"`await self._gate.decide({', '.join(params)})` on its unmodified parameters. {FIX}"
            )
    return out


def check_chain(tree: ast.Module | None, found: list[UseLike]) -> list[str]:
    if tree is None:
        return [f"{DISPATCHER}: missing; the act producer moved. {FIX}"]
    out: list[str] = []
    makers = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_act_from_ticket"]
    first = makers[0].args.args[0] if len(makers) == 1 and makers[0].args.args else None
    if first is None or first.annotation is None or _attr_chain(first.annotation)[-1:] != ["GateTicket"]:
        out.append(f"{DISPATCHER}: no single module-level _act_from_ticket(ticket: GateTicket, ...). {FIX}")
    for use in found:
        where = f"{use.module}:{use.line}: {use.scope}"
        if (
            use.name == "Act"
            and use.kind == "call"
            and (use.module, use.scope) != (DISPATCHER, "_act_from_ticket")
        ):
            out.append(f"{where} builds Act outside _act_from_ticket. {FIX}")
        if use.name == "issue" and (use.module, use.scope, use.kind) != (
            DISPATCHER,
            "Dispatcher._ready",
            "call",
        ):
            out.append(f"{where} uses .issue outside Dispatcher._ready. {FIX}")
        if use.name == "_ready" and use.module == DISPATCHER and use.cls == "Dispatcher" and (
                use.scope not in READY_CALLERS or use.kind != "call"):  # fmt: skip
            out.append(f"{where} reaches Dispatcher._ready: only dispatch and dispatch_confirmed may. {FIX}")
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Dispatcher"]
    if len(classes) != 1 or (ready := _method(classes[0], "_ready")) is None:
        return [*out, f"{DISPATCHER}: no single Dispatcher with one _ready. {FIX}"]
    out += _ready_body(ready) + _decide_feed(_method(classes[0], "dispatch"))
    for scope, how in READY_CALLERS.items():
        func = _method(classes[0], scope.split(".")[1])
        for call in _calls(func, ["self", "_ready"]) if func is not None else []:
            if len(call.args) < 2 or not _grant_ok(func, how, call.args[1]):  # type: ignore[arg-type]
                source = "await self._gate.decide" if how == "decide" else "a checked ConfirmedDecision"
                out.append(
                    f"{DISPATCHER}:{call.lineno}: {scope} passes _ready a grant not from {source}. {FIX}"
                )
    return out
