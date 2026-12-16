"""Guardrail (F019): nothing builds a client action, and hc.act sends nothing.

In this build **no** module outside hc/wire/act.py (defines ActBody) and hc/wire/codec.py (defines Act and
the Message union) may reference Act or ActBody. F037 relaxes this to exactly hc/act/dispatcher.py, and only
together with the GateTicket check (plan.md 2.1). Separately, modules under hc/act may not import hc.server,
may not use the codec's `dump`, and may not call .send / .write / .drain.

Caught: `from hc.wire[.codec|.act] import Act/ActBody` (aliased, relative or star), any `.Act` / `.ActBody`
attribute (so `codec.Act(...)`, `.model_validate`, `.model_construct`, `.model_copy` on them), and
`getattr(x, "Act")` / `getattr(x, "ActBody")` with a string literal. Under hc/act also:
`from hc import server` (absolute or relative), any `.dump` attribute or imported `dump`, and
`.send/.write/.drain` calls or getattr with those literals.
Known limits: computed names (`getattr(x, "A" + "ct")`), importlib tricks and eval are not traced (the import
guardrail forbids importlib outside allowed modules and eval/exec everywhere); and an Act can be built
without naming it, through `codec.parse(...)` or a TypeAdapter over `Message` on an act payload. Those are
read paths today (the server parses client messages); F037's review must check no producer uses them.
"""

import ast
from pathlib import Path

NAMES = frozenset({"Act", "ActBody"})
WIRE = frozenset({"hc.wire", "hc.wire.codec", "hc.wire.act"})
EXEMPT = frozenset({"wire/act.py", "wire/codec.py"})
SEND_CALLS = frozenset({"send", "write", "drain"})


def _absolute(node: ast.ImportFrom, rel: str) -> str:
    """The absolute module an ImportFrom refers to, resolving `from .. import x` against the file."""
    if not node.level:
        return node.module or ""
    package = ["hc", *rel.split("/")[:-1]]
    base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
    return ".".join([*base, *([node.module] if node.module else [])])


def _is_server(module: str, names: set[str]) -> bool:
    return module == "hc.server" or module.startswith("hc.server.") or (module == "hc" and "server" in names)


def violations(hc_root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(hc_root.rglob("*.py")):
        rel = path.relative_to(hc_root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        in_act = rel.startswith("act/")
        exempt = rel in EXEMPT
        for node in ast.walk(tree):
            where = f"{rel}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.ImportFrom):
                module = _absolute(node, rel)
                names = {a.name for a in node.names}
                if not exempt and module in WIRE and (names & NAMES or "*" in names):
                    found.append(f"{where} imports Act/ActBody: only the dispatcher may, and only from F037")
                if in_act and _is_server(module, names):
                    found.append(f"{where} hc.act imports hc.server: the dispatcher sends nothing in F019")
                if in_act and module in WIRE and "dump" in names:
                    found.append(f"{where} hc.act imports the wire dump: nothing is serialised to send")
            elif isinstance(node, ast.Import) and in_act:
                if any(_is_server(a.name, set()) for a in node.names):
                    found.append(f"{where} hc.act imports hc.server")
            elif isinstance(node, ast.Attribute):
                if node.attr in NAMES and not exempt:
                    found.append(f"{where} references .{node.attr}")
                if in_act and node.attr == "dump":
                    found.append(f"{where} hc.act uses .dump: nothing is serialised to send")
            if isinstance(node, ast.Call):
                func = node.func
                literal = (
                    node.args[1].value
                    if isinstance(func, ast.Name) and func.id == "getattr" and len(node.args) >= 2
                    and isinstance(node.args[1], ast.Constant) else None
                )  # fmt: skip
                if literal in NAMES and not exempt:
                    found.append(f"{where} getattr(..., {literal!r})")
                if in_act and literal in SEND_CALLS:
                    found.append(f"{where} hc.act getattr(..., {literal!r}): nothing may be sent in F019")
                if in_act and isinstance(func, ast.Attribute) and func.attr in SEND_CALLS:
                    found.append(f"{where} hc.act calls .{func.attr}(): nothing may be sent in F019")
    return found
