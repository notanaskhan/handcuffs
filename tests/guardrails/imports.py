"""Import-boundary checker for brain/hc (F008). Rules: plan.md section 2.1 plus hard-coded safety boundaries.

`violations(hc_root, plan_text)` returns one `<path>:<line>: <rule>. Fix: <what to do>` string per problem.
"""

import ast
import re
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT_PACKAGE = "(root)"

# Hard boundaries: enforced even if plan.md's table were edited to allow them.
HARD = {
    (
        "prompts",
        "agents",
    ): "personality must not reach the planner prompt (spec B-20). Fix: keep persona wording "
    "in agents.persona and apply it outside prompts",
    (
        "safety",
        "providers",
    ): "the gate calls decisions only through the decide interface, so a provider outage "
    "can't crash or bypass it. Fix: call hc.decide from safety, never hc.providers",
}
THIRD_PARTY = {"wire": {"pydantic"}, "providers": {"httpx"}}
NETWORK = {
    "socket",
    "_socket",
    "ssl",
    "http",
    "urllib",
    "socketserver",
    "smtplib",
    "ftplib",
    "imaplib",
    "poplib",
    "xmlrpc",
    "wsgiref",
    "webbrowser",
}
NETWORK_ALLOWED_SUBMODULES = {"urllib.parse"}
ASYNC_NET = {
    "open_connection",
    "start_server",
    "open_unix_connection",
    "start_unix_server",
    "create_connection",
    "create_unix_connection",
    "create_server",
    "create_unix_server",
    "create_datagram_endpoint",
    "sock_connect",
}
DYNAMIC_MODULES = {"runpy", "pkgutil"}
IMPORTLIB_ALLOWED = {"importlib.resources", "importlib.metadata"}
DYNAMIC_CALLS = {"__import__", "exec", "eval", "compile"}
SERVER_FIX = "Fix: go through hc.server"
MATRIX_FIX = "Fix: depend on an allowed package or change the plan first"


def _network_allowed(name: str, from_base: bool) -> bool:
    if any(name == ok or name.startswith(ok + ".") for ok in NETWORK_ALLOWED_SUBMODULES):
        return True
    return from_base and name == "urllib"  # `from urllib import parse`: the members are checked separately


def parse_matrix(plan_text: str) -> dict[str, set[str]]:
    """Package -> hc packages it may import, from the table in plan.md section 2.1 (core added for all)."""
    section = plan_text.split("### 2.1", 1)[1].split("Hard boundaries", 1)[0]
    matrix: dict[str, set[str]] = {}
    for row in section.splitlines():
        m = re.match(r"\|\s*`(\w+)`\s*\|[^|]*\|([^|]*)\|", row)
        if not m:
            continue
        pkg, cell = m.group(1), m.group(2).strip()
        if cell == "stdlib only":
            allowed: set[str] = set()
        elif cell == "everything above":
            allowed = set(matrix)
        else:
            allowed = {re.sub(r"\(.*?\)|`", "", part).strip() for part in cell.split(",")}
        matrix[pkg] = allowed | {"core"}
    return matrix


def _package_of(rel: Path) -> str:
    if len(rel.parts) == 1:
        return ROOT_PACKAGE if rel.stem == "__init__" else rel.stem
    return rel.parts[0]


def _module_name(rel: Path) -> str:
    parts = ["hc", *rel.with_suffix("").parts]
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _hc_packages(hc_root: Path) -> set[str]:
    return {p.name for p in hc_root.iterdir() if p.is_dir() and (p / "__init__.py").exists()} | {
        p.stem for p in hc_root.glob("*.py") if p.stem != "__init__"
    }


def _imports(tree: ast.AST, module: str, is_package: bool) -> Iterator[tuple[int, str, bool]]:
    """Yield (line, dotted name, from_base) per import; from_base marks the X of `from X import ...`.

    Relative imports are resolved, and imported names are yielded as possible submodules, so
    `from hc import agents` counts as importing hc.agents.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name, False
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = module.split(".") if is_package else module.split(".")[:-1]
                base = base[: len(base) - (node.level - 1)]
                target = ".".join(base + ([node.module] if node.module else []))
            else:
                target = node.module or ""
            yield node.lineno, target, True
            for alias in node.names:
                yield node.lineno, f"{target}.{alias.name}", False


def _check_file(path: Path, hc_root: Path, matrix: dict[str, set[str]], known: set[str]) -> list[str]:
    rel = path.relative_to(hc_root)
    shown = f"brain/hc/{rel.as_posix()}"
    pkg = _package_of(rel)
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as err:
        return [f"{shown}:{err.lineno}: syntax error, imports can't be checked. Fix: make the file parse"]
    out: list[str] = []

    def bad(line: int, rule: str) -> None:
        out.append(f"{shown}:{line}: {rule}")

    if pkg != ROOT_PACKAGE and pkg not in matrix:
        bad(1, f"package {pkg!r} is not in plan.md 2.1. Fix: add it to the table with what it may import")
    allowed = matrix.get(pkg, {"core"})
    for line, name, from_base in _imports(tree, _module_name(rel), rel.stem == "__init__"):
        parts = name.split(".")
        if parts[0] == "hc":
            if len(parts) == 1 or parts[1] not in known:
                continue  # the root package itself (e.g. hc.__version__) or a non-package attribute
            target = parts[1]
            if target == pkg:
                continue
            if (pkg, target) in HARD:
                bad(line, f"{pkg} must not import {target}: {HARD[(pkg, target)]}")
            elif pkg == ROOT_PACKAGE or target not in allowed:
                bad(line, f"{pkg} may not import hc.{target} (plan.md 2.1). {MATRIX_FIX}")
            continue
        top = parts[0]
        if top == "httpx" and pkg != "providers":
            bad(line, "only hc.providers makes HTTP calls. Fix: go through a provider adapter")
        elif top in NETWORK and pkg != "server" and not _network_allowed(name, from_base):
            bad(line, f"{name} opens network connections; only hc.server may. {SERVER_FIX}")
        elif top == "importlib" and len(parts) > 1 and ".".join(parts[:2]) not in IMPORTLIB_ALLOWED:
            bad(line, f"dynamic import ({name}) bypasses this check. Fix: use a static import")
        elif top == "importlib" and len(parts) == 1 and not from_base:
            bad(
                line,
                "import importlib bypasses this check. Fix: import importlib.resources/metadata directly",
            )
        elif top in DYNAMIC_MODULES:
            bad(line, f"{top} loads code dynamically. Fix: use a static import")
        elif top == "asyncio" and len(parts) == 2 and parts[1] in ASYNC_NET and pkg != "server":
            bad(line, f"asyncio.{parts[1]} opens network connections; only hc.server may. {SERVER_FIX}")
        elif top not in sys.stdlib_module_names and top not in THIRD_PARTY.get(pkg, set()) and top != "hc":
            bad(
                line,
                f"third-party package {top!r} is not allowed in {pkg}. Fix: add it to plan.md and the "
                "guardrail with an ADR, or use the stdlib",
            )
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in DYNAMIC_CALLS:
            bad(node.lineno, f"{node.func.id}() runs or loads code dynamically. Fix: use static code")
        elif isinstance(node, ast.Attribute) and node.attr in ASYNC_NET and pkg != "server":
            bad(node.lineno, f".{node.attr}() opens network connections; only hc.server may. {SERVER_FIX}")
        elif (
            isinstance(node, ast.Attribute)
            and node.attr == "modules"
            and isinstance(node.value, ast.Name)
            and node.value.id == "sys"
        ):
            bad(node.lineno, "sys.modules access can load or swap modules. Fix: use a static import")
    return out


def violations(hc_root: Path, plan_text: str) -> list[str]:
    matrix = parse_matrix(plan_text)
    known = _hc_packages(hc_root)
    found: list[str] = []
    for path in sorted(hc_root.rglob("*.py")):
        if "__pycache__" not in path.parts:
            found.extend(_check_file(path, hc_root, matrix, known))
    return found
