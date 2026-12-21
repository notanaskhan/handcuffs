"""F101 guardrails for the menu-bar app's brain path (docs/sprints/F101.md § 5.2, Rev 2 R3/R4; ADR 0032).

`violations(hc_root)` returns one `<path>:<line>: <rule>. Fix: <what to do>` string per problem:
- G-B1: the app's descriptor variables (HC_APP_FD, HC_APP_STOP_FD) are named only in cli/session_cmd.py and
  cli/spawn.py (which writes the stop fd for the client), and nothing in hc/ calls `os.read` on a name
  containing "stop" (the brain never reads the stop line).
- G-B3: `subprocess.Popen` in cli/spawn.py never gets `process_group`, `preexec_fn` or `setsid`-like keywords,
  and `start_new_session` only as `own_session(env)` (False in an app tree), so an app tree's client stays in
  the tree's process group (the app signals the group). Elsewhere it leads its own session (ADR 0046).
- G-B4: no HC_TEST_* environment variable is named anywhere in hc/ (no test seam in production code).
- G-B5: the app path (APP_PATH: session_cmd, task_body and, F180, app_tasks, app/progress, app/result; F153
  app/prompter, app/confirm_card)
  imports neither hc.session.confirm_terminal (the terminal prompter opens /dev/tty) nor hc.cli.live_phrase
  (the F036 phrase prompt).
- G-B6: the app path names none of arm_live, live_arm, LiveState, LiveRun, add_stop_hook, live_phrase,
  ArmExchange, Mode.LIVE; `run_one` has no parameter named or annotated `live`.
"""

import ast
from pathlib import Path

APP_PATH = (
    "cli/session_cmd.py",
    "cli/task_body.py",
    "cli/app_tasks.py",
    "cli/app_turn.py",
    "app/progress.py",
    "app/result.py",
    "app/prompter.py",
    "app/confirm_card.py",
)  # F185: the task body moved to cli/app_turn.py; F153: the pop-up's prompter and card
FD_NAMES = ("HC_APP_FD", "HC_APP_STOP_FD")
FD_HOLDERS = {"cli/session_cmd.py", "cli/spawn.py"}
NO_PROMPTS = ("hc.session.confirm_terminal", "hc.cli.live_phrase")
LIVE_NAMES = ("arm_live", "live_arm", "LiveState", "LiveRun", "add_stop_hook", "live_phrase", "ArmExchange")
GROUP_KEYWORDS = ("start_new_session", "process_group", "preexec_fn", "setsid")
FIX_FD = "Fix: only `hc session` takes the app's fds; the stop line goes to the client via spawn.client_env"
FIX_GROUP = "Fix: the client must stay in the tree's process group (ADR 0032); don't detach it"
FIX_LIVE = "Fix: Live arming stays in cli/run_cmd.py (F036 G1/G7); an app tree is Rehearsal only until F120"


def _names(tree: ast.AST) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            out.append((node.lineno, node.id))
        elif isinstance(node, ast.Attribute):
            out.append((node.lineno, node.attr))
        elif isinstance(node, ast.alias):
            out.append((getattr(node, "lineno", 0), node.name.rsplit(".", 1)[-1]))
            out.append((getattr(node, "lineno", 0), node.name))
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.append((node.lineno, node.module))
            out.append((node.lineno, node.module.rsplit(".", 1)[-1]))
            out.extend((node.lineno, f"{node.module}.{alias.name}") for alias in node.names)
    return out


def _strings(tree: ast.AST) -> list[tuple[int, str]]:
    return [
        (n.lineno, n.value)
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def violations(hc_root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(hc_root.rglob("*.py")):
        rel = path.relative_to(hc_root).as_posix()
        shown = f"brain/hc/{rel}"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for line, text in _strings(tree):
            if rel not in FD_HOLDERS and any(name in text for name in FD_NAMES):
                found.append(f"{shown}:{line}: G-B1 names the app's descriptors. {FIX_FD}")
            if "HC_TEST_" in text:
                found.append(
                    f"{shown}:{line}: G-B4 names a HC_TEST_* variable. Fix: inject test seams, never env"
                )
        for node in ast.walk(tree):
            reads = isinstance(node, ast.Call) and _dotted(node.func) == "os.read" and bool(node.args)
            if reads and "stop" in ast.unparse(node.args[0]).lower():  # type: ignore[attr-defined]
                found.append(f"{shown}:{node.lineno}: G-B1 reads the stop line. {FIX_FD}")
            if rel == "cli/spawn.py" and isinstance(node, ast.Call) and _dotted(node.func).endswith("Popen"):
                for kw in node.keywords:
                    if kw.arg == "start_new_session" and ast.unparse(kw.value) == "own_session(env)":
                        continue
                    if kw.arg in GROUP_KEYWORDS:
                        found.append(
                            f"{shown}:{node.lineno}: G-B3 detaches the client ({kw.arg}). {FIX_GROUP}"
                        )
        if rel not in APP_PATH:
            continue
        for line, name in _names(tree):
            if name in NO_PROMPTS:
                found.append(f"{shown}:{line}: G-B5 imports {name}. Fix: an app tree has no terminal; use "
                             "the pop-up's AppPrompter (F153) and never the phrase prompt")  # fmt: skip
            if name in LIVE_NAMES:
                found.append(f"{shown}:{line}: G-B6 names {name}. {FIX_LIVE}")
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "LIVE"
                and _dotted(node.value).endswith("Mode")
            ):
                found.append(f"{shown}:{node.lineno}: G-B6 names Mode.LIVE. {FIX_LIVE}")
            if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef) and node.name == "run_one":
                for arg in [*node.args.args, *node.args.kwonlyargs]:
                    note = ast.unparse(arg.annotation) if arg.annotation is not None else ""
                    if "live" in arg.arg.lower() or "live" in note.lower():
                        found.append(f"{shown}:{node.lineno}: G-B6 run_one takes {arg.arg}. {FIX_LIVE}")
    return found
