"""Guardrail (F019): nothing builds a client action, and hc.act sends nothing.

In this build **no** module outside hc/wire/act.py (defines ActBody) and hc/wire/codec.py (defines Act and
the Message union) may reference Act or ActBody. F037 relaxes this to exactly hc/act/dispatcher.py, and only
together with the GateTicket check (plan.md 2.1). Separately, modules under hc/act may not import hc.server,
may not import the codec's `dump`, and may not call .send / .write / .drain.

Caught: `from hc.wire[.codec|.act] import Act/ActBody` (aliased too) and star imports from them, any
`.Act` / `.ActBody` attribute (so `codec.Act(...)`, `.model_validate`, `.model_construct`, `.model_copy` on
them), and `getattr(x, "Act")` / `getattr(x, "ActBody")` with a string literal.
Known limits: computed names (`getattr(x, "A" + "ct")`), `importlib` tricks, and eval are not traced; the
import guardrail already forbids importlib outside allowed modules and eval/exec everywhere.
"""

import ast
from pathlib import Path

NAMES = frozenset({"Act", "ActBody"})
WIRE = frozenset({"hc.wire", "hc.wire.codec", "hc.wire.act"})
EXEMPT = frozenset({"wire/act.py", "wire/codec.py"})
SEND_CALLS = frozenset({"send", "write", "drain"})


def _module(path: Path, hc_root: Path) -> str:
    return path.relative_to(hc_root).as_posix()


def violations(hc_root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(hc_root.rglob("*.py")):
        rel = _module(path, hc_root)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        in_act = rel.startswith("act/")
        for node in ast.walk(tree):
            where = f"{rel}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                names = {a.name for a in node.names}
                if rel not in EXEMPT and module in WIRE and (names & NAMES or "*" in names):
                    found.append(f"{where} imports Act/ActBody: only the dispatcher may, and only from F037")
                if in_act and (module == "hc.server" or module.startswith("hc.server.")):
                    found.append(f"{where} hc.act imports hc.server: the dispatcher sends nothing in F019")
                if in_act and module in WIRE and "dump" in names:
                    found.append(f"{where} hc.act imports the wire dump: nothing is serialised to send")
            elif isinstance(node, ast.Import) and in_act:
                if any(a.name == "hc.server" or a.name.startswith("hc.server.") for a in node.names):
                    found.append(f"{where} hc.act imports hc.server")
            elif isinstance(node, ast.Attribute) and node.attr in NAMES and rel not in EXEMPT:
                found.append(f"{where} references .{node.attr}")
            elif isinstance(node, ast.Call):
                func = node.func
                if (isinstance(func, ast.Name) and func.id == "getattr" and len(node.args) >= 2
                        and isinstance(node.args[1], ast.Constant) and node.args[1].value in NAMES
                        and rel not in EXEMPT):  # fmt: skip
                    found.append(f"{where} getattr(..., {node.args[1].value!r})")
                if in_act and isinstance(func, ast.Attribute) and func.attr in SEND_CALLS:
                    found.append(f"{where} hc.act calls .{func.attr}(): nothing may be sent in F019")
    return found
