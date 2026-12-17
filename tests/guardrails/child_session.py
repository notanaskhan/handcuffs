"""G-S1 (fix-child-session, ADR 0046 addendum): every process hc starts leads its own session.

On macOS, TIOCSTI lets any process in the same session as hc's controlling terminal push `y⏎` into that
terminal, where the Live confirm card would read it as approval. A child that called setsid() has no
controlling terminal, so its TIOCSTI fails (EACCES). `violations(hc_root)` scans every module under
`hc_root` and returns one `<path>:<line>: G-S1 <rule>. Fix: <what to do>` string per problem:
- a subprocess starter (`subprocess.Popen/run/call/check_call/check_output`, `asyncio.create_subprocess_*`)
  without `start_new_session=True` (a literal), or with a `**kwargs` splat that hides it;
- the one exception: `cli/spawn.py`'s client `Popen` passes `start_new_session=own_session(env)`, which keeps
  the client in an app tree's process group (ADR 0032; the app signals the group, the tree has no terminal);
- `os.posix_spawn`/`os.posix_spawnp` without `setsid=True`;
- any starter that can't start a new session (`os.system`, `os.popen`, `os.fork`, `os.forkpty`, `os.exec*`,
  `os.spawn*`, `pty.*`, `subprocess.getoutput`/`getstatusoutput`), or the event loop's
  `subprocess_exec`/`subprocess_shell`;
- a starter named other than as the function of a call (`spawn = subprocess.Popen`, `partial(...)`), which
  this scan couldn't check.
"""

import ast
from pathlib import Path

from guardrails.key_env_spawn import STARTERS, _aliases, _starter

TAKES_SESSION = {
    "subprocess.Popen", "subprocess.run", "subprocess.call", "subprocess.check_call",
    "subprocess.check_output", "asyncio.create_subprocess_exec", "asyncio.create_subprocess_shell",
}  # fmt: skip
TAKES_SETSID = {"os.posix_spawn", "os.posix_spawnp"}
LOOP_STARTERS = {"subprocess_exec", "subprocess_shell"}
CLIENT = ("cli/spawn.py", "own_session(env)")
FIX = "Fix: start every child in its own session (start_new_session=True; ADR 0046)"


def _named(node: ast.AST, aliases: dict[str, tuple[str, str | None]]) -> str | None:
    """The starter a bare reference names (`subprocess.Popen`, or `Popen` imported from subprocess)."""
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        module = aliases.get(node.value.id)
        if module and module[1] is None and node.attr in STARTERS[module[0]]:
            return f"{module[0]}.{node.attr}"
    if isinstance(node, ast.Name) and node.id in aliases:
        module, attr = aliases[node.id]
        if attr is not None and attr in STARTERS[module]:
            return f"{module}.{attr}"
    return None


def _call_problem(rel: str, name: str, call: ast.Call) -> str | None:
    if any(k.arg is None for k in call.keywords):
        return f"{name} with **kwargs (start_new_session can't be checked)"
    kw = {k.arg: k.value for k in call.keywords}
    if name in TAKES_SETSID:
        value = kw.get("setsid")
        ok = isinstance(value, ast.Constant) and value.value is True
        return None if ok else f"{name} without setsid=True"
    if name not in TAKES_SESSION:
        return f"{name} can't start a new session"
    value = kw.get("start_new_session")
    if value is None:
        return f"{name} without start_new_session"
    if (rel, ast.unparse(value)) == CLIENT and name == "subprocess.Popen":
        return None
    if isinstance(value, ast.Constant) and value.value is True:
        return None
    return f"{name} with start_new_session={ast.unparse(value)}, not True"


def _annotations(tree: ast.AST) -> set[int]:
    """Every node inside a type annotation (`list[subprocess.Popen[bytes]]` names a type, starts nothing)."""
    roots: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.arg | ast.AnnAssign) and node.annotation is not None:
            roots.append(node.annotation)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.returns is not None:
            roots.append(node.returns)
    return {id(n) for root in roots for n in ast.walk(root)}


def violations(hc_root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(hc_root.rglob("*.py")):
        rel = path.relative_to(hc_root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        aliases = _aliases(tree)
        called = _annotations(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and (name := _starter(node, aliases)) is not None:
                called.add(id(node.func))
                if (problem := _call_problem(rel, name, node)) is not None:
                    found.append(f"brain/hc/{rel}:{node.lineno}: G-S1 {problem}. {FIX}")
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in LOOP_STARTERS:
                found.append(f"brain/hc/{rel}:{node.lineno}: G-S1 loop.{node.attr} is not allowed. {FIX}")
            elif id(node) not in called and (name := _named(node, aliases)) is not None:
                found.append(f"brain/hc/{rel}:{node.lineno}: G-S1 {name} used but not called. {FIX}")
    return found
