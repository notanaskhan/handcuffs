"""F107 G-K7 (docs/sprints/F107.md Rev 2 R9): the session tree spawns only hc-client, with a filtered
env.

The menu-bar app gives `hc session` the provider keys in its environment (ADR 0042). So every process the
brain could start from that environment must get an explicit, filtered env. `violations(hc_root)` walks the
import closure of `hc.cli.session_cmd` (absolute `hc.*` imports, resolved to files under `hc_root`; the brain
uses no relative imports) and returns one `<path>:<line>: G-K7 <rule>. Fix: <what to do>` string per problem:
- any process-starting call in the closure other than `cli/spawn.py`'s `subprocess.Popen`;
- that `Popen` without `env=`, or with `env=os.environ` (or `dict(os.environ)`);
- `cli/demo/apps.py` or `cli/hygiene/gitproc.py` (which run `open` and `git` with the inherited env) in the
  closure.
"""

import ast
from pathlib import Path

ROOT_MODULE = "hc.cli.session_cmd"
ALLOWED = "cli/spawn.py"
OFF_PATH = ("cli/demo/apps.py", "cli/hygiene/gitproc.py")
STARTERS = {
    "subprocess": {"Popen", "run", "call", "check_call", "check_output", "getoutput", "getstatusoutput"},
    "asyncio": {"create_subprocess_exec", "create_subprocess_shell"},
    "os": {"system", "popen", "posix_spawn", "posix_spawnp", "fork", "forkpty", *(
        f"exec{s}" for s in ("l", "le", "lp", "lpe", "v", "ve", "vp", "vpe")), *(
        f"spawn{s}" for s in ("l", "le", "lp", "lpe", "v", "ve", "vp", "vpe"))},
    "pty": {"spawn", "fork"},
}  # fmt: skip
FIX = "Fix: the session tree spawns only hc-client, with spawn.client_env (F107 R9)"


def _file(hc_root: Path, module: str) -> Path | None:
    rel = module.split(".")[1:]
    for candidate in (hc_root.joinpath(*rel).with_suffix(".py"), hc_root.joinpath(*rel, "__init__.py")):
        if candidate.is_file():
            return candidate
    return None


def _imports(tree: ast.AST) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names if a.name == "hc" or a.name.startswith("hc.")}
        elif (isinstance(node, ast.ImportFrom) and node.module and node.level == 0
              and (node.module == "hc" or node.module.startswith("hc."))):  # fmt: skip
            out.add(node.module)
            out |= {f"{node.module}.{a.name}" for a in node.names}  # `from hc.x import module`
    return out


def closure(hc_root: Path) -> dict[str, ast.AST]:
    """rel path -> parsed module, for every hc module reachable from ROOT_MODULE (package __init__s
    included)."""
    seen: dict[str, ast.AST] = {}
    todo = [ROOT_MODULE]
    while todo:
        module = todo.pop()
        parts = module.split(".")
        for depth in range(2, len(parts) + 1):  # parents' __init__ run on import too
            path = _file(hc_root, ".".join(parts[:depth]))
            if path is None:
                continue
            rel = path.relative_to(hc_root).as_posix()
            if rel in seen:
                continue
            seen[rel] = ast.parse(path.read_text(), filename=rel)
            todo.extend(_imports(seen[rel]))
    return seen


def _aliases(tree: ast.AST) -> dict[str, tuple[str, str | None]]:
    """local name -> (module, attribute or None) for the starter modules."""
    out: dict[str, tuple[str, str | None]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name in STARTERS:
                    out[a.asname or a.name] = (a.name, None)
        elif isinstance(node, ast.ImportFrom) and node.module in STARTERS:
            for a in node.names:
                out[a.asname or a.name] = (node.module, a.name)
    return out


def _starter(call: ast.Call, aliases: dict[str, tuple[str, str | None]]) -> str | None:
    func = call.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        module = aliases.get(func.value.id)
        if module and module[1] is None and func.attr in STARTERS[module[0]]:
            return f"{module[0]}.{func.attr}"
    if isinstance(func, ast.Name) and func.id in aliases:
        module, attr = aliases[func.id]
        if attr is not None and attr in STARTERS[module]:
            return f"{module}.{attr}"
    return None


def _environ(node: ast.AST) -> bool:
    """`os.environ`, or a call wrapping it (`dict(os.environ)`, `os.environ.copy()`)."""
    return any(isinstance(n, ast.Attribute) and n.attr == "environ" for n in ast.walk(node))


def violations(hc_root: Path) -> list[str]:
    found: list[str] = []
    modules = closure(hc_root)
    for rel in OFF_PATH:
        if rel in modules:
            found.append(f"brain/hc/{rel}:1: G-K7 reachable from hc session. {FIX}")
    for rel, tree in sorted(modules.items()):
        aliases = _aliases(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or (name := _starter(node, aliases)) is None:
                continue
            where = f"brain/hc/{rel}:{node.lineno}: G-K7"
            if rel != ALLOWED or name != "subprocess.Popen":
                found.append(f"{where} {name} in the session tree. {FIX}")
                continue
            env = next((k.value for k in node.keywords if k.arg == "env"), None)
            if env is None:
                found.append(f"{where} Popen without env=. {FIX}")
            elif _environ(env):
                found.append(f"{where} Popen with the brain's own environ. {FIX}")
    return found
