"""Guardrail (F019, relaxed by F037 rev 2 item 6): only the dispatcher builds a client action, only from a
GateTicket, and hc.act sends nothing.

Outside hc/wire/act.py (defines ActBody) and hc/wire/codec.py (defines Act and the Message union), exactly
one module may reference Act or ActBody: hc/act/dispatcher.py, and there only inside its module-level
`_act_from_ticket`, which takes a parameter annotated `GateTicket` (minted by hc.safety.tickets); type
annotations may name them anywhere. The dispatcher may not use `model_construct` or `model_copy` (they
skip validation, or keep a ticket over changed fields). Nothing outside hc/wire may use a pydantic
`TypeAdapter`, and hc/act may not use the codec's `parse` or `dump`, so an Act can't be built
without naming it. Separately, hc/act may not import hc.server or call .send / .write / .drain (sending is
F049's, through the server).

Caught: `from hc.wire[.codec|.act] import Act/ActBody` (aliased, relative or star) outside the dispatcher,
any `.Act` / `.ActBody` attribute outside it, bare `Act` / `ActBody` names in the dispatcher outside
`_act_from_ticket`, and `getattr(x, "Act")` with a string literal. Known limits: computed names, importlib
tricks and eval are not traced (the import guardrail forbids importlib outside allowed modules and eval/exec
everywhere). The server and hello parse client messages with `codec.parse`: read paths, never an act.
"""

import ast
from pathlib import Path

NAMES = frozenset({"Act", "ActBody"})
WIRE = frozenset({"hc.wire", "hc.wire.codec", "hc.wire.act"})
EXEMPT = frozenset({"wire/act.py", "wire/codec.py"})
PRODUCER = "act/dispatcher.py"
SEND_CALLS = frozenset({"send", "write", "drain"})
UNCHECKED = frozenset({"model_construct", "model_copy"})
CODEC_IO = frozenset({"dump", "parse"})


def _absolute(node: ast.ImportFrom, rel: str) -> str:
    """The absolute module an ImportFrom refers to, resolving `from .. import x` against the file."""
    if not node.level:
        return node.module or ""
    package = ["hc", *rel.split("/")[:-1]]
    base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
    return ".".join([*base, *([node.module] if node.module else [])])


def _is_server(module: str, names: set[str]) -> bool:
    return module == "hc.server" or module.startswith("hc.server.") or (module == "hc" and "server" in names)


def _takes_ticket(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    args = func.args
    for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
        note = arg.annotation
        if (isinstance(note, ast.Name) and note.id == "GateTicket") or (
            isinstance(note, ast.Constant) and note.value == "GateTicket"
        ):
            return True
    return False


BUILDER = "_act_from_ticket"


def _ticket_scoped(tree: ast.AST) -> set[int]:
    """ids of every node inside the one builder: a module-level `_act_from_ticket` taking a GateTicket.

    By exact name, not by annotation alone: `def g(t: GateTicket, raw: dict): return Act(**raw)` would
    otherwise pass while building the act from something other than the ticket (evaluator review).
    """
    inside: set[int] = set()
    body = tree.body if isinstance(tree, ast.Module) else []
    for node in body:
        if isinstance(node, ast.FunctionDef) and node.name == BUILDER and _takes_ticket(node):
            inside.update(id(n) for n in ast.walk(node))
    return inside


def _annotations(tree: ast.AST) -> set[int]:
    """ids of every node inside a type annotation (naming a type builds nothing)."""
    notes: list[ast.expr | None] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign | ast.arg):
            notes.append(node.annotation)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            notes.append(node.returns)
    return {id(n) for note in notes if note is not None for n in ast.walk(note)}


def _producer(tree: ast.AST, rel: str) -> list[str]:
    found: list[str] = []
    scoped = _ticket_scoped(tree) | _annotations(tree)
    for node in ast.walk(tree):
        where = f"{rel}:{getattr(node, 'lineno', 0)}"
        named = (isinstance(node, ast.Name) and node.id in NAMES) or (
            isinstance(node, ast.Attribute) and node.attr in NAMES
        )
        if named and id(node) not in scoped:
            found.append(f"{where} uses Act/ActBody outside a function taking a GateTicket")
        if isinstance(node, ast.Attribute) and node.attr in UNCHECKED:
            found.append(f"{where} uses .{node.attr}: build the act through validation only")
    return found


def _type_adapter(node: ast.AST) -> bool:
    return (
        (isinstance(node, ast.Name) and node.id == "TypeAdapter")
        or (isinstance(node, ast.Attribute) and node.attr == "TypeAdapter")
        or (isinstance(node, ast.alias) and node.name == "TypeAdapter")
    )


def _getattr_literal(node: ast.Call) -> object:
    func = node.func
    if isinstance(func, ast.Name) and func.id == "getattr" and len(node.args) >= 2:
        arg = node.args[1]
        return arg.value if isinstance(arg, ast.Constant) else None
    return None


def violations(hc_root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(hc_root.rglob("*.py")):
        rel = path.relative_to(hc_root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        in_act, exempt, producer = rel.startswith("act/"), rel in EXEMPT, rel == PRODUCER
        if producer:
            found.extend(_producer(tree, rel))
        for node in ast.walk(tree):
            where = f"{rel}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.ImportFrom):
                module = _absolute(node, rel)
                names = {a.name for a in node.names}
                if not exempt and module in WIRE and "*" in names:
                    found.append(f"{where} star import from the wire hides Act/ActBody")
                if not exempt and not producer and module in WIRE and names & NAMES:
                    found.append(f"{where} imports Act/ActBody: only the dispatcher may (F037)")
                if in_act and _is_server(module, names):
                    found.append(f"{where} hc.act imports hc.server: the dispatcher sends nothing")
                if in_act and module in WIRE and names & CODEC_IO:
                    found.append(f"{where} hc.act imports the wire dump/parse: acts come from tickets only")
            elif isinstance(node, ast.Import) and in_act:
                if any(_is_server(a.name, set()) for a in node.names):
                    found.append(f"{where} hc.act imports hc.server")
            elif isinstance(node, ast.Attribute):
                if node.attr in NAMES and not exempt and not producer:
                    found.append(f"{where} references .{node.attr}")
                if in_act and node.attr in CODEC_IO:
                    found.append(f"{where} hc.act uses .{node.attr}: acts come from tickets only")
            if not rel.startswith("wire/") and _type_adapter(node):
                found.append(f"{where} uses a TypeAdapter outside hc.wire: it could build an Act unnamed")
            if isinstance(node, ast.Call):
                literal = _getattr_literal(node)
                if literal in NAMES and not exempt:
                    found.append(f"{where} getattr(..., {literal!r})")
                if in_act and literal in SEND_CALLS:
                    found.append(f"{where} hc.act getattr(..., {literal!r}): nothing may be sent")
                if in_act and isinstance(node.func, ast.Attribute) and node.func.attr in SEND_CALLS:
                    found.append(f"{where} hc.act calls .{node.func.attr}(): nothing may be sent")
    return found
