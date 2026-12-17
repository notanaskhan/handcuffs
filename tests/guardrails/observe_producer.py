"""Guardrail (F040): hc/act/observe.py is the only module that may build a wire `observe` request.

No module under brain/hc may reference Observe or ObserveBody except the producer (act/observe.py) and
the two wire modules that define and decode them (wire/codec.py, wire/observe.py). Exemptions are exact
paths, never patterns. Mirrors F019's act_producer: caught are `from hc.wire[.codec|.observe] import
Observe/ObserveBody` (aliased, relative or star), any `.Observe` / `.ObserveBody` attribute, and
`getattr(x, "Observe")` / `getattr(x, "ObserveBody")` with a string literal, and the literal "observe" as a
message type: a dict key `"type": "observe"` or a keyword `type="observe"` (a raw payload for parse).
Known limits (as F019): computed names, importlib tricks and eval are not traced (the import guardrail
forbids those), and `codec.parse(...)` or a TypeAdapter over `Message` can decode an observe payload without
naming it. Those are read paths; F030's review must check no producer uses them.
"""

import ast
from pathlib import Path

NAMES = frozenset({"Observe", "ObserveBody"})
WIRE = frozenset({"hc.wire", "hc.wire.codec", "hc.wire.observe"})
PRODUCER = "act/observe.py"
EXEMPT = frozenset({PRODUCER, "wire/codec.py", "wire/observe.py"})


def _absolute(node: ast.ImportFrom, rel: str) -> str:
    """The absolute module an ImportFrom refers to, resolving `from .. import x` against the file."""
    if not node.level:
        return node.module or ""
    package = ["hc", *rel.split("/")[:-1]]
    base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
    return ".".join([*base, *([node.module] if node.module else [])])


def _getattr_literal(node: ast.Call) -> object:
    func = node.func
    if isinstance(func, ast.Name) and func.id == "getattr" and len(node.args) >= 2:
        arg = node.args[1]
        return arg.value if isinstance(arg, ast.Constant) else None
    return None


def _observe_type(node: ast.AST) -> bool:
    def observe(v: ast.AST | None) -> bool:
        return isinstance(v, ast.Constant) and v.value == "observe"

    if isinstance(node, ast.Dict):
        return any(isinstance(k, ast.Constant) and k.value == "type" and observe(v)
                   for k, v in zip(node.keys, node.values, strict=True))  # fmt: skip
    if isinstance(node, ast.Call):
        return any(kw.arg == "type" and observe(kw.value) for kw in node.keywords)
    return False


def violations(hc_root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(hc_root.rglob("*.py")):
        rel = path.relative_to(hc_root).as_posix()
        if rel in EXEMPT:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            where = f"{rel}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.ImportFrom) and _absolute(node, rel) in WIRE:
                names = {a.name for a in node.names}
                if names & NAMES or "*" in names:
                    found.append(f"{where} imports Observe/ObserveBody: only {PRODUCER} may build one")
            elif isinstance(node, ast.Attribute) and node.attr in NAMES:
                found.append(f"{where} references .{node.attr}: only {PRODUCER} may build one")
            elif isinstance(node, ast.Call) and _getattr_literal(node) in NAMES:
                found.append(f"{where} getattr(..., {_getattr_literal(node)!r}): only {PRODUCER} may")
            if _observe_type(node):
                found.append(f"{where} builds a message of type 'observe': only {PRODUCER} may")
    return found
