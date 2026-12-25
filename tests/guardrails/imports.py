"""Import-boundary checker for brain/hc (F008). Rules: plan.md section 2.1 plus hard-coded safety boundaries.

`violations(hc_root, plan_text)` returns one `<path>:<line>: <rule>. Fix: <what to do>` string per problem.

Covered: plain, relative, aliased, star and `from hc import pkg` imports; `hc.<pkg>` attribute chains on
any name bound by `import hc...`; `getattr`/`vars` with a string literal; builtins and `__builtins__`;
network modules and asyncio helpers in any import or attribute form; dynamic loading and process spawning.
Module aliases (`import sys as s`, `import os as o`) are tracked like the names themselves; `__dict__`,
`globals()`, `locals()`, `pickle` and `marshal` are banned.
Known limits (an AST check can't see them): getattr with a computed string, copying a module into a
plain variable (`x = os; x.system(...)`), reaching a module through
another module's attribute (`some_module.hc`), C extensions, and code the checked files read from disk at
runtime. Review catches those.
"""

import ast
import re
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT_PACKAGE = "(root)"

# Hard boundaries: enforced even if plan.md's table were edited to allow them.
HARD = {
    ("prompts", "agents"): "personality must not reach the planner prompt (spec B-20). Fix: keep persona "
    "wording in agents.persona and apply it outside prompts",
    ("safety", "providers"): "the gate calls decisions only through the decide interface, so a provider "
    "outage can't crash or bypass it. Fix: call hc.decide from safety, never hc.providers",
}  # fmt: skip
THIRD_PARTY = {"wire": {"pydantic"}, "providers": {"httpx", "websockets"}}  # websockets: ADR 0088 (Flux)
NETWORK = {"socket", "_socket", "ssl", "http", "urllib", "socketserver", "smtplib", "ftplib", "imaplib",
           "poplib", "xmlrpc", "wsgiref", "webbrowser", "multiprocessing.connection",
           "multiprocessing.managers"}  # fmt: skip
NETWORK_ALLOWED = {"urllib.parse"}
ASYNC_NET = {"open_connection", "start_server", "open_unix_connection", "start_unix_server",
             "create_connection", "create_unix_connection", "create_server", "create_unix_server",
             "create_datagram_endpoint", "sock_connect"}  # fmt: skip
DYNAMIC_MODULES = {"runpy", "pkgutil", "builtins", "ctypes", "code", "codeop", "pickle", "marshal", "shelve"}
IMPORTLIB_ALLOWED = {"importlib.resources", "importlib.metadata"}
# The files that may load libSystem / libproc: extended ACLs (F088 security review) and the kernel's process
# path and kinfo_proc for host detection (F179 (a), ADR 0031). Plain `ctypes` only.
CTYPES_ALLOWED = {"brain/hc/core/fs_acl.py", "brain/hc/core/proc_path.py"}
DYNAMIC_NAMES = {"__import__", "exec", "eval", "compile", "__builtins__", "entry_points", "globals", "locals"}
DYNAMIC_ATTRS = {"__import__", "__builtins__", "entry_points", "__dict__"}  # x.compile (re.compile) is fine
OS_SPAWN = {"system", "popen", "fork", "forkpty", "posix_spawn", "posix_spawnp"} | {
    f"{kind}{suffix}"
    for kind in ("exec", "spawn")
    for suffix in ("l", "le", "lp", "lpe", "v", "ve", "vp", "vpe")
}
SUBPROCESS_ALLOWED = {"cli"}  # the CLI spawns the client helper (plan.md section 1)
SERVER_FIX = "Fix: go through hc.server"
MATRIX_FIX = "Fix: depend on an allowed package or change the plan first"
STATIC_FIX = "Fix: use a static import"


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


def _known_packages(hc_root: Path, matrix: dict[str, set[str]]) -> set[str]:
    dirs = {p.name for p in hc_root.iterdir() if p.is_dir() and p.name != "__pycache__"}
    modules = {p.stem for p in hc_root.glob("*.py") if p.stem != "__init__"}
    return set(matrix) | dirs | modules


def _imports(tree: ast.AST, module: str, is_package: bool) -> Iterator[tuple[int, str, bool]]:
    """Yield (line, dotted name, from_base) per import; from_base marks the X of `from X import ...`.

    Relative imports are resolved; imported names are yielded as possible submodules (`from hc import
    agents` counts as hc.agents); a star import is yielded as `<module>.*`.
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


def _bound_names(tree: ast.AST, module: str) -> set[str]:
    """Local names bound to a top-level module by `import m`, `import m.x` or `import m as alias`."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == module or alias.name.startswith(module + "."):
                    names.add(alias.asname if alias.asname and alias.name == module else module)
    return names


def _literal_lookups(tree: ast.AST) -> Iterator[tuple[int, str | None, str]]:
    """(line, object name or None, string) for getattr(obj, "lit", ...) and vars(obj)["lit"]."""
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
                and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)):  # fmt: skip
            obj = node.args[0].id if isinstance(node.args[0], ast.Name) else None
            yield node.lineno, obj, node.args[1].value
        elif (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Call)
              and isinstance(node.value.func, ast.Name) and node.value.func.id == "vars"
              and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str)):  # fmt: skip
            args = node.value.args
            obj = args[0].id if args and isinstance(args[0], ast.Name) else None
            yield node.lineno, obj, node.slice.value


class _File:
    def __init__(self, shown: str, pkg: str, allowed: set[str], known: set[str]) -> None:
        self.shown, self.pkg, self.allowed, self.known = shown, pkg, allowed, known
        self.out: list[str] = []

    def bad(self, line: int, rule: str) -> None:
        self.out.append(f"{self.shown}:{line}: {rule}")

    def hc_target(self, line: int, target: str) -> None:
        if target == self.pkg or target not in self.known:
            return
        if (self.pkg, target) in HARD:
            self.bad(line, f"{self.pkg} must not import {target}: {HARD[(self.pkg, target)]}")
        elif self.pkg == ROOT_PACKAGE or target not in self.allowed:
            self.bad(line, f"{self.pkg} may not import hc.{target} (plan.md 2.1). {MATRIX_FIX}")

    def module(self, line: int, name: str, from_base: bool) -> None:
        parts = name.split(".")
        top, pkg = parts[0], self.pkg
        if top == "hc":
            if parts[-1] == "*":
                self.bad(
                    line, f"star import from {'.'.join(parts[:-1])} hides what is used. Fix: import names"
                )
            if len(parts) > 1:
                self.hc_target(line, parts[1])
            return
        dotted = ".".join(parts[:2])
        if top == "httpx" and pkg != "providers":
            self.bad(line, "only hc.providers makes HTTP calls. Fix: go through a provider adapter")
        elif (
            (top in NETWORK or dotted in NETWORK)
            and pkg != "server"
            and not self._network_ok(name, from_base)
        ) or (top == "asyncio" and parts[-1] in ASYNC_NET and pkg != "server"):
            self.bad(line, f"{name} opens network connections; only hc.server may. {SERVER_FIX}")
        elif top == "importlib" and ((len(parts) == 1 and not from_base) or (len(parts) > 1 and
                                     dotted not in IMPORTLIB_ALLOWED)):  # fmt: skip
            self.bad(line, f"{name} imports dynamically and bypasses this check. {STATIC_FIX}")
        elif name == "ctypes" and self.shown in CTYPES_ALLOWED:
            pass
        elif top in DYNAMIC_MODULES or parts[-1] in DYNAMIC_NAMES:
            self.bad(line, f"{name} loads or runs code dynamically. {STATIC_FIX}")
        elif name == "sys.modules":
            self.bad(line, "sys.modules access can load or swap modules. " + STATIC_FIX)
        elif top == "subprocess" and pkg not in SUBPROCESS_ALLOWED:
            self.bad(line, "only hc.cli may spawn processes. Fix: ask the CLI to start the helper")
        elif top == "os" and parts[-1] in OS_SPAWN:
            self.bad(line, f"{name} runs other programs. Fix: use subprocess from hc.cli")
        elif top not in sys.stdlib_module_names and top not in THIRD_PARTY.get(pkg, set()):
            self.bad(line, f"third-party package {top!r} is not allowed in {pkg}. Fix: add it to plan.md and "
                     "this guardrail with an ADR, or use the stdlib")  # fmt: skip

    @staticmethod
    def _network_ok(name: str, from_base: bool) -> bool:
        if any(name == ok or name.startswith(ok + ".") for ok in NETWORK_ALLOWED):
            return True
        return from_base and name == "urllib"  # `from urllib import parse`: members are checked separately


def _check_tree(tree: ast.AST, f: _File, module: str, is_package: bool) -> None:
    for line, name, from_base in _imports(tree, module, is_package):
        f.module(line, name, from_base)
    hc_names = _bound_names(tree, "hc")
    sys_names = _bound_names(tree, "sys") | {"sys"}
    os_names = _bound_names(tree, "os") | {"os"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            owner, attr = node.value.id, node.attr
            if owner in hc_names:
                f.hc_target(node.lineno, attr)
            elif owner in sys_names and attr == "modules":
                f.bad(node.lineno, "sys.modules access can load or swap modules. " + STATIC_FIX)
            elif owner in os_names and attr in OS_SPAWN:
                f.bad(node.lineno, f"os.{attr} runs other programs. Fix: use subprocess from hc.cli")
        if isinstance(node, ast.Attribute) and node.attr in ASYNC_NET and f.pkg != "server":
            f.bad(node.lineno, f".{node.attr}() opens network connections; only hc.server may. {SERVER_FIX}")
        if isinstance(node, ast.Attribute) and node.attr in DYNAMIC_ATTRS:
            f.bad(node.lineno, f".{node.attr} loads or runs code dynamically. {STATIC_FIX}")
        if isinstance(node, ast.Name) and node.id in DYNAMIC_NAMES:
            f.bad(node.lineno, f"{node.id} loads or runs code dynamically. {STATIC_FIX}")
    for line, owner, literal in _literal_lookups(tree):
        if owner in hc_names:
            f.hc_target(line, literal)
        elif literal in ASYNC_NET and f.pkg != "server":
            f.bad(
                line, f"getattr(..., {literal!r}) opens network connections; only hc.server may. {SERVER_FIX}"
            )
        elif literal in DYNAMIC_NAMES or literal == "modules" or literal in OS_SPAWN:
            f.bad(line, f"getattr(..., {literal!r}) loads or runs code dynamically. {STATIC_FIX}")


def violations(hc_root: Path, plan_text: str) -> list[str]:
    matrix = parse_matrix(plan_text)
    known = _known_packages(hc_root, matrix)
    found: list[str] = []
    for directory in sorted(p for p in hc_root.rglob("*") if p.is_dir() and "__pycache__" not in p.parts):
        if not (directory / "__init__.py").exists() and any(directory.glob("*.py")):
            rel = directory.relative_to(hc_root).as_posix()
            found.append(f"brain/hc/{rel}/__init__.py:1: package directory without __init__.py. Fix: add one")
    for path in sorted(hc_root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(hc_root)
        shown = f"brain/hc/{rel.as_posix()}"
        pkg = _package_of(rel)
        f = _File(shown, pkg, matrix.get(pkg, {"core"}), known)
        if pkg != ROOT_PACKAGE and pkg not in matrix:
            f.bad(
                1, f"package {pkg!r} is not in plan.md 2.1. Fix: add it to the table with what it may import"
            )
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as err:
            f.bad(err.lineno or 1, "syntax error, imports can't be checked. Fix: make the file parse")
        else:
            _check_tree(tree, f, _module_name(rel), rel.stem == "__init__")
        found.extend(f.out)
    return found
