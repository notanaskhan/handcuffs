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
- `confirmed`: session/confirm.py only (defined in safety/tickets.py).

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
}
ATTRIBUTE_ONLY = frozenset({"_key", "_mint"})  # private attributes; a module-level `_key()` helper is fine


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
        for node in ast.walk(tree):
            for name in _names(node):
                if name in ATTRIBUTE_ONLY and not isinstance(node, ast.Attribute):
                    continue
                where = f"{rel}:{getattr(node, 'lineno', 0)}"
                if name in ALLOWED and rel not in ALLOWED[name]:
                    found.append(
                        f"{where} uses {name!r}: only {sorted(ALLOWED[name])} may (ticket key material)"
                    )
            if _imports_ledger(node) and not rel.startswith("safety/"):
                found.append(
                    f"{rel}:{node.lineno} imports hc.safety.ledger: the gate's records stay in hc.safety"
                )
    return found


def _imports_ledger(node: ast.AST) -> bool:
    """`import hc.safety.ledger`, `from hc.safety import ledger`, `from hc.safety.ledger import x`, and the
    relative forms (`from ..safety import ledger`, `from . import ledger`). Other names `ledger` are fine."""
    if isinstance(node, ast.Import):
        return any(a.name == "hc.safety.ledger" or a.name.startswith("hc.safety.ledger.") for a in node.names)
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
        if module.endswith("safety.ledger") or module == "ledger":
            return True
        return (module.endswith("safety") or not module) and any(a.name == "ledger" for a in node.names)
    return False
