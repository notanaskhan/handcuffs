"""Guardrail (F037 rev 2 item 9): only hc.safety.tickets touches gate-ticket key material.

Names (as a name, attribute, import, argument, keyword or getattr literal) and where they may appear:
- `TicketKeys`, `new_session`: safety/tickets.py, and session/tickets_wiring.py, which builds the keys and
  hands `new_session` to the server as its key provider (cli may not import safety, plan.md 2.1).
- `._key`, `._mint` (attributes): safety/tickets.py; importing hc.safety.ledger (the gate's
  decision records): hc.safety only.
- `ticket_key`: the wire field (wire/session.py) and the hello_ok builder (server/hello.py).
Calls and references:
- `HelloOk` / `HelloOkBody`: built only in server/hello.py (defined in hc.wire).
- `hello_ok`: server/hello.py, and server/server.py, which passes the provider's return value straight in.
- `issue`: act/dispatcher.py only (defined in safety/tickets.py).
- `confirmed`, `approve`: session/confirm.py only (defined in safety/tickets.py).
- `TicketWiring` and its `rotate_key` handle (= `new_session`): session/tickets_wiring.py and cli/serve.py.
- In any module that imports hc.safety.tickets (outside it): no `__new__`, `__globals__`,
  `__getattribute__` or `attrgetter` (re-check; the runtime registry is the real fix).
- Importing hc.safety.ticket_registry (the confirmed-decision registry split out of tickets.py):
  safety/tickets.py only. It touches no other guarded name, so no other allowlist names it.
Security review additions:
- `_MINT_TOKEN` (the private constructor token): safety/tickets.py only, in any form; `_TOKEN` as an
  attribute, import or string lookup likewise (a plain local `_TOKEN` elsewhere is unrelated).
- Calls to `ConfirmedDecision(`, `GateTicket(` and `TicketIssuer(`: safety/tickets.py only.
- `getattr(x, "<lit>")`, `vars(x)["<lit>"]` and `methodcaller("<lit>")` naming `issue`, `confirmed`,
  `approve` or `_TOKEN`: nowhere outside safety/tickets.py (a string lookup hides the caller).

Known limits: like the other AST guardrails, computed attribute names and aliasing through containers
are not traced; review catches those.
"""

import ast
from pathlib import Path

TICKETS = "safety/tickets.py"
WIRING = "session/tickets_wiring.py"
ALLOWED: dict[str, frozenset[str]] = {
    "TicketKeys": frozenset({TICKETS, WIRING}),
    "new_session": frozenset({TICKETS, WIRING}),
    "_key": frozenset({TICKETS}),
    "_mint": frozenset({TICKETS}),
    "ticket_key": frozenset({"wire/session.py", "server/hello.py"}),
    "HelloOk": frozenset({"server/hello.py", "wire/codec.py"}),
    "HelloOkBody": frozenset({"server/hello.py", "wire/session.py", "wire/codec.py"}),
    "hello_ok": frozenset({"server/hello.py", "server/server.py"}),
    "issue": frozenset({"act/dispatcher.py", TICKETS}),
    "confirmed": frozenset({"session/confirm.py", TICKETS}),
    "approve": frozenset({"session/confirm.py", TICKETS}),
    "_TOKEN": frozenset({TICKETS}),
    "_MINT_TOKEN": frozenset({TICKETS}),
    # The wiring's key-rotation handle (keys.new_session): any holder could rotate the session key.
    "TicketWiring": frozenset({WIRING, "cli/serve.py"}),
    "rotate_key": frozenset({WIRING, "cli/serve.py"}),
}
# Reflection that could build or reach a tickets object without its constructor (security re-check).
REFLECTION = frozenset({"__new__", "__globals__", "__getattribute__", "attrgetter"})
CONSTRUCTORS = frozenset({"ConfirmedDecision", "GateTicket", "TicketIssuer"})
HIDDEN = frozenset({"issue", "confirmed", "approve", "_TOKEN", "_MINT_TOKEN"})
ATTRIBUTE_ONLY = frozenset({"_key", "_mint"})  # private attributes; a module-level `_key()` helper is fine
# `_TOKEN` as a plain local name is fine elsewhere (label_words has a regex by that name); as an attribute,
# an import or a string lookup it is reaching for the tickets constructor token.
NOT_A_PLAIN_NAME = frozenset({"_TOKEN"})


def _names(node: ast.AST) -> list[str]:
    """Every identifier this node spells that the rules care about."""
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Attribute):
        return [node.attr]
    if isinstance(node, ast.alias):
        return [node.asname or node.name.split(".")[-1], *node.name.split(".")]
    if isinstance(node, ast.arg):
        return [node.arg]
    if isinstance(node, ast.keyword) and node.arg:
        return [node.arg]
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return [node.name]
    if isinstance(node, ast.ImportFrom) and node.module:
        return node.module.split(".")
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    ):
        return [node.args[1].value]
    return []


def violations(hc_root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(hc_root.rglob("*.py")):
        rel = path.relative_to(hc_root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        uses_tickets = any(_imports_tickets(n) for n in ast.walk(tree))
        for node in ast.walk(tree):
            if uses_tickets and rel != TICKETS and any(n in REFLECTION for n in _names(node)):
                where = f"{rel}:{getattr(node, 'lineno', 0)}"
                found.append(f"{where} uses reflection in a module that imports hc.safety.tickets")
            for name in _names(node):
                if name in ATTRIBUTE_ONLY and not isinstance(node, ast.Attribute):
                    continue
                if name in NOT_A_PLAIN_NAME and isinstance(node, ast.Name):
                    continue
                where = f"{rel}:{getattr(node, 'lineno', 0)}"
                if name in ALLOWED and rel not in ALLOWED[name]:
                    found.append(
                        f"{where} uses {name!r}: only {sorted(ALLOWED[name])} may (ticket key material)"
                    )
            if rel != TICKETS and _constructs(node):
                found.append(f"{rel}:{node.lineno} builds a ticket capability: only hc.safety.tickets may")
            literal = _string_lookup(node)
            if rel != TICKETS and literal in HIDDEN:
                found.append(f"{rel}:{node.lineno} looks up {literal!r} by string: call it by name")
            if _imports_safety_module(node, "ticket_registry") and rel != TICKETS:
                found.append(
                    f"{rel}:{node.lineno} imports hc.safety.ticket_registry: only hc.safety.tickets may"
                )
            if _imports_ledger(node) and not rel.startswith("safety/"):
                found.append(
                    f"{rel}:{node.lineno} imports hc.safety.ledger: the gate's records stay in hc.safety"
                )
    return found


def _constructs(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    return (isinstance(func, ast.Name) and func.id in CONSTRUCTORS) or (
        isinstance(func, ast.Attribute) and func.attr in CONSTRUCTORS
    )


def _literal(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _func_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    return node.attr if isinstance(node, ast.Attribute) else None


def _string_lookup(node: ast.AST) -> str | None:
    """The literal in getattr(x, "lit"), vars(x)["lit"] or methodcaller("lit", ...), else None."""
    if isinstance(node, ast.Call):
        name = _func_name(node.func)
        if name == "getattr" and len(node.args) >= 2:
            return _literal(node.args[1])
        if name == "methodcaller" and node.args:
            return _literal(node.args[0])
    vars_call = isinstance(node, ast.Subscript) and isinstance(node.value, ast.Call)
    if vars_call and _func_name(node.value.func) == "vars":  # type: ignore[attr-defined]
        return _literal(node.slice)  # type: ignore[attr-defined]
    return None


def _imports_tickets(node: ast.AST) -> bool:
    if isinstance(node, ast.Import):
        return any(a.name == "hc.safety.tickets" for a in node.names)
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
        if module.endswith("safety.tickets") or module == "tickets":
            return True
        return (module.endswith("safety") or not module) and any(a.name == "tickets" for a in node.names)
    return False


def _imports_safety_module(node: ast.AST, name: str) -> bool:
    """`import hc.safety.<name>`, `from hc.safety import <name>`, `from hc.safety.<name> import x`, and the
    relative forms (`from ..safety import <name>`, `from . import <name>`). Other uses are fine."""
    dotted = f"hc.safety.{name}"
    if isinstance(node, ast.Import):
        return any(a.name == dotted or a.name.startswith(dotted + ".") for a in node.names)
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
        if module.endswith(f"safety.{name}") or module == name:
            return True
        return (module.endswith("safety") or not module) and any(a.name == name for a in node.names)
    return False


def _imports_ledger(node: ast.AST) -> bool:
    return _imports_safety_module(node, "ledger")
