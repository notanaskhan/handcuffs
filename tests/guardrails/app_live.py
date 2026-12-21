"""F120 guardrails G-L1 / G-L2 (contract § 1, Rev 1 E8): where an app tree's Live can come from.

- G-L1a: the string "HC_APP_LIVE" is named only in cli/session_cmd.py (the spawn variable is read there only).
- G-L1b: `take_live(` is called only in `session_main`, and `live_capable=` is passed only there.
- G-L1c: hc.cli.app_live is imported only by cli/session_cmd.py.
- G-L1d: `Tree.on_message` names nothing containing "live" (no channel message reaches Live state).
- G-L1e: nothing in hc/ assigns an attribute named `live` or `act_sender`, or calls setattr with either name;
  `def live` / `def act_sender` exist only as `Tree` methods in cli/session_cmd.py.
- G-L2: cli/run_cmd.py doesn't import hc.cli.app_live (the CLI keeps `--live` plus the typed phrase), and
  cli/app_live.py imports neither the phrase prompt nor the terminal prompter.
"""

import ast
from pathlib import Path

LIVE_ENV = "HC_APP_LIVE"
SESSION = "cli/session_cmd.py"
APP_LIVE = "hc.cli.app_live"
SEAMS = ("live", "act_sender")
NO_PROMPTS = ("hc.cli.live_phrase", "hc.session.confirm_terminal")


def _imports(tree: ast.AST) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
            out.update(f"{node.module}.{alias.name}" for alias in node.names)
    return out


def _func_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _enclosing_functions(tree: ast.AST) -> dict[ast.AST, str]:
    """Every node → the name of the innermost function it sits in ('' at module level)."""
    owner: dict[ast.AST, str] = {}

    def visit(node: ast.AST, name: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = child.name if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef) else name
            owner[child] = inner
            visit(child, inner)

    visit(tree, "")
    return owner


def file_violations(rel: str, source: str) -> list[str]:
    found: list[str] = []
    tree = ast.parse(source)
    owner = _enclosing_functions(tree)
    if rel != SESSION and LIVE_ENV in source:
        found.append(f"{rel}: G-L1a names {LIVE_ENV}")
    if rel != SESSION and APP_LIVE in _imports(tree):
        found.append(f"{rel}: G-L1c imports {APP_LIVE}")
    if rel == "cli/app_live.py":
        found.extend(f"{rel}: G-L2 imports {name}" for name in NO_PROMPTS if name in _imports(tree))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _func_name(node.func)
            if name == "take_live" and (rel != SESSION or owner.get(node) != "session_main"):
                found.append(f"{rel}:{node.lineno}: G-L1b calls take_live outside session_main")
            for kw in node.keywords:
                if kw.arg == "live_capable" and (rel != SESSION or owner.get(node) != "session_main"):
                    found.append(f"{rel}:{node.lineno}: G-L1b passes live_capable outside session_main")
            if name == "setattr" and len(node.args) >= 2:
                attr = node.args[1]
                if not isinstance(attr, ast.Constant) or attr.value in SEAMS:
                    found.append(f"{rel}:{node.lineno}: G-L1e setattr may set a Live seam")
        targets: list[ast.AST] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, ast.AugAssign | ast.AnnAssign):
            targets = [node.target]
        for target in targets:
            if not isinstance(target, ast.Attribute) or target.attr not in SEAMS:
                continue
            # `.act_sender =` anywhere; `.live =` on anything tree-like (a heads-up's own `live` flag is fine)
            if target.attr == "act_sender" or "tree" in ast.unparse(target.value).lower():
                found.append(f"{rel}:{node.lineno}: G-L1e assigns .{target.attr}")
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                seam = isinstance(item, ast.FunctionDef) and item.name in SEAMS
                if seam and (rel != SESSION or node.name != "Tree"):
                    found.append(f"{rel}:{item.lineno}: G-L1e defines {node.name}.{item.name}")
                if isinstance(item, ast.FunctionDef) and node.name == "Tree" and item.name == "on_message":
                    names = [n.id for n in ast.walk(item) if isinstance(n, ast.Name)]
                    names += [n.attr for n in ast.walk(item) if isinstance(n, ast.Attribute)]
                    if any("live" in n.lower() for n in names):
                        found.append(f"{rel}:{item.lineno}: G-L1d Tree.on_message names Live")
        top = isinstance(node, ast.FunctionDef) and node.name in SEAMS and owner.get(node, "") == ""
        if top and not any(
            isinstance(p, ast.ClassDef) for p in ast.walk(tree) if node in getattr(p, "body", [])
        ):
            found.append(f"{rel}:{node.lineno}: G-L1e defines a module-level {node.name}")
    if rel == "cli/run_cmd.py" and APP_LIVE in _imports(tree):
        found.append(f"{rel}: G-L2 imports {APP_LIVE}")
    return found


def violations(hc_root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(hc_root.rglob("*.py")):
        found.extend(file_violations(path.relative_to(hc_root).as_posix(), path.read_text()))
    return found
