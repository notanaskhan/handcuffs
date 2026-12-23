"""F179 guardrails (docs/sprints/F179.md § 7): kernel host facts only, the app's language only from the turn,
and the wait barrier in front of every confirmed ticket. Each scan has a planted meta test."""

import ast
import inspect
from pathlib import Path

import pytest

from hc.session.confirm import ConfirmQueue

ROOT = Path(__file__).resolve().parents[2]
HC = ROOT / "brain/hc"
COMM_TEXT = ("comm=", "-o comm")  # ps arguments, inside any string literal
COMM_NAMES = frozenset({"p_comm", "e_login", "e_wmesg"})  # kinfo_proc name fields, as a whole word
COMM_FIX = ("argv[0] / comm is spoofable (F179 (a)). Fix: read the kernel's path and kinfo_proc through "
            "hc.core.proc_path (kernel_path, bsd_info)")  # fmt: skip
LANGUAGE_FIX = ("the gate's ui_language comes only from the turn's observation (F179 (b)). Fix: pass the "
                "observation's app_language to Session.begin_turn")  # fmt: skip
WAITED_FIX = "every confirm resolution is a wait (F179 (c)). Fix: pass waited=session.mark_waited"


def _docstrings(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                ids.add(id(first.value))
    return ids


def _code_words(source: str) -> list[str]:
    """String literals (not docstrings), names and attribute names: what the code uses, not what it says."""
    tree = ast.parse(source)
    docs = _docstrings(tree)
    words: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            words.append(node.value)
        elif isinstance(node, ast.Attribute):
            words.append(node.attr)
        elif isinstance(node, ast.Name):
            words.append(node.id)
        elif isinstance(node, ast.alias):
            words.append(node.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            words.append(node.module)
    return words


def comm_reads(root: Path) -> list[str]:
    found = []
    for path in sorted((root / "brain/hc").rglob("*.py")):
        words = _code_words(path.read_text(encoding="utf-8"))
        hits = {n for n in COMM_TEXT if any(n in word for word in words)} | (COMM_NAMES & set(words))
        found += [f"{path.relative_to(root)}: `{needle}`: {COMM_FIX}" for needle in sorted(hits)]
    return found


def ui_language_setters(root: Path) -> list[str]:
    """`ui_language=` keywords in hc/: only the Session's own (its GateContext, its test seam, begin_turn)."""
    found = []
    for path in sorted((root / "brain/hc").rglob("*.py")):
        rel = str(path.relative_to(root))
        if rel in ("brain/hc/session/session.py", "brain/hc/safety/gate.py"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and any(k.arg == "ui_language" for k in node.keywords):
                found.append(f"{rel}:{node.lineno}: sets ui_language: {LANGUAGE_FIX}")
    return found


def confirm_calls_without_waited(root: Path) -> list[str]:
    found = []
    for path in sorted((root / "brain/hc").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr == "confirm" and not any(k.arg == "waited" for k in node.keywords):
                found.append(f"{path.relative_to(root)}:{node.lineno}: confirm without waited=: {WAITED_FIX}")
    return found


def _method(source: str, name: str) -> ast.AsyncFunctionDef:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == name:
            return node
    raise AssertionError(f"Session.{name} is gone")


def _cu_branch(node: ast.AST) -> bool:
    """vision-core: an `if cu is not None:` block (a computer-use step: every step is judged on its own fresh
    hit-test, so the AX step check doesn't apply; hc.session.cu_submit)."""
    test = getattr(node, "test", None)
    return (isinstance(node, ast.If) and isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
            and test.left.id == "cu" and isinstance(test.ops[0], ast.IsNot))  # fmt: skip


def _call_lines(fn: ast.AST, attr: str) -> list[int]:
    skipped = {id(n) for branch in ast.walk(fn) if _cu_branch(branch) for n in ast.walk(branch)}
    return [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == attr and id(n) not in skipped]  # fmt: skip


def barrier_order(source: str) -> list[str]:
    """Both Session entries re-check after a wait before they reach the dispatcher (F179 (c)); since F051 the
    same call is the step check before every armed act step (`_before_step`, step_check.py)."""
    problems = []
    for entry, dispatch in (("submit", "dispatch"), ("submit_confirmed", "dispatch_confirmed")):
        fn = _method(source, entry)
        checks, sends = _call_lines(fn, "_before_step"), _call_lines(fn, dispatch)
        if not checks or not sends or max(checks) > min(sends):
            problems.append(f"Session.{entry} must call _before_step before {dispatch}")
    if not _call_lines(_method(source, "submit_confirmed"), "mark"):
        problems.append("Session.submit_confirmed must mark the barrier (a ConfirmedDecision means a wait)")
    return problems


# --- the real tree ---------------------------------------------------------------------------------------


def test_no_comm_or_argv_reads_in_hc() -> None:
    assert comm_reads(ROOT) == []
    host = (HC / "cli/host.py").read_text(encoding="utf-8")
    assert "from hc.core.proc_path import" in host and "/bin/ps" not in host and "subprocess" not in host


def test_only_the_session_sets_ui_language() -> None:
    assert ui_language_setters(ROOT) == []
    run_cmd = (HC / "cli/run_cmd.py").read_text(encoding="utf-8")
    assert "ui_language" not in run_cmd


def test_every_confirm_passes_waited_and_waited_is_required() -> None:
    assert confirm_calls_without_waited(ROOT) == []
    waited = inspect.signature(ConfirmQueue.confirm).parameters["waited"]
    assert waited.kind is inspect.Parameter.KEYWORD_ONLY and waited.default is inspect.Parameter.empty


def test_the_barrier_stands_before_both_dispatcher_calls() -> None:
    assert barrier_order((HC / "session/session.py").read_text(encoding="utf-8")) == []


def test_refocus_builds_no_observe_itself() -> None:
    words = _code_words((HC / "session/refocus.py").read_text(encoding="utf-8"))
    assert not {"build_observe", "hc.act.observe", "Sender", "send"} & set(words)


# --- planted: each scan can fail -------------------------------------------------------------------------


def _tree(tmp_path: Path, rel: str, source: str) -> Path:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("source", ['ARGS = ["-o", "ppid=,comm="]\n', 'X = "-o comm"\n', "y = info.p_comm\n"])
def test_planted_comm_read_fails(tmp_path: Path, source: str) -> None:
    assert comm_reads(_tree(tmp_path, "brain/hc/cli/host.py", source))


def test_planted_ui_language_setter_fails(tmp_path: Path) -> None:
    root = _tree(tmp_path, "brain/hc/cli/run_cmd.py", "build_session(target=t, ui_language=mac())\n")
    assert ui_language_setters(root)


def test_planted_confirm_without_waited_fails(tmp_path: Path) -> None:
    root = _tree(
        tmp_path, "brain/hc/session/loop.py", "async def f(q, d, r, c):\n    await q.confirm(d, r, c)\n"
    )
    assert confirm_calls_without_waited(root)


@pytest.mark.parametrize(("old", "new"), [
    ("refused = self._refused_first(action) or await self._before_step(action, judged)",
     "refused = self._refused_first(action)"),
    ("        async with self._lock(action):\n            self.barrier.mark()\n",
     "        async with self._lock(action):\n"),
])  # fmt: skip
def test_planted_barrier_removals_fail(old: str, new: str) -> None:
    source = (HC / "session/session.py").read_text(encoding="utf-8")
    assert old in source
    assert barrier_order(source.replace(old, new))
