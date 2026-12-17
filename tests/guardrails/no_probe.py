"""Guardrail (F089 evaluator delta): only `hc check` probes. Under brain/hc/session and brain/hc/cli, no file
other than session/check_once.py and cli/check_cmd.py may import `hc.providers.probe` (in any form) or
name `probe_latency` (a name, an attribute or a `getattr` string). So `hc run` start can't probe, even
through a direct import that a module-attribute spy in a test would miss.
"""

import ast
from pathlib import Path

ALLOWED = frozenset({"brain/hc/session/check_once.py", "brain/hc/cli/check_cmd.py"})
PACKAGES = ("brain/hc/session", "brain/hc/cli")
MODULE = "hc.providers.probe"
NAME = "probe_latency"
FIX = "Fix: only `hc check` (session/check_once.py) probes; read cached results via providers.latency"


def _hits(tree: ast.AST) -> list[int]:
    lines = []
    for node in ast.walk(tree):
        bad = False
        if isinstance(node, ast.Import):
            bad = any(a.name == MODULE or a.name.startswith(MODULE + ".") for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            named = any(a.name == "probe" for a in node.names)
            bad = module == MODULE or (module == "hc.providers" and named)
        elif isinstance(node, ast.Name):
            bad = node.id == NAME
        elif isinstance(node, ast.Attribute):
            bad = node.attr == NAME
        elif isinstance(node, ast.Constant):
            bad = node.value in (NAME, MODULE)
        if bad:
            lines.append(getattr(node, "lineno", 0))
    return lines


def violations(root: Path) -> list[str]:
    out = []
    for package in PACKAGES:
        for path in sorted((root / package).rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            if rel in ALLOWED:
                continue
            for line in _hits(ast.parse(path.read_text(encoding="utf-8"), filename=rel)):
                out.append(f"{rel}:{line}: probing outside hc check. {FIX}")
    return out
