"""F185 guardrails (contract § 5.3 G-R2/G-R3, Rev 2 R9 G-R5, R16 G-R6), each with a planted meta test:

- G-R2: a `task_cancel` is built in exactly one place (hc/session/task_handoff.py); `hc run` never imports the
  hand-off.
- G-R3: `TaskScope.cancel` and `AppTasks.accept` are plain functions with no `await` (nothing interleaves).
- G-R5: `hc run` never passes a `scope=`; only hc/cli/app_tasks.py constructs a `TaskScope`.
- G-R6: a ConfirmQueue registered with the switch in an app tree is registered with the task's scope too."""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2] / "brain" / "hc"
FIX = "fix: see docs/sprints/F185.md § 5.3 / Rev 2 R9, R16 (ADR 0051)"


def sources() -> dict[str, str]:
    return {str(p.relative_to(ROOT)): p.read_text(encoding="utf-8") for p in ROOT.rglob("*.py")}


def builds_task_cancel(src: str) -> bool:
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            if name in ("TaskCancel", "TaskCancelBody"):
                return True
    return False


def g_r2(files: dict[str, str]) -> list[str]:
    bad = [
        name for name, src in files.items() if builds_task_cancel(src) and name != "session/task_handoff.py"
    ]
    run_cmd = files.get("cli/run_cmd.py", "")
    if "task_handoff" in run_cmd:
        bad.append("cli/run_cmd.py imports task_handoff")
    return bad


def awaits_in(src: str, cls: str, method: str) -> list[str]:
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for item in node.body:
                if isinstance(item, ast.AsyncFunctionDef) and item.name == method:
                    return [f"{cls}.{method} is async"]
                if isinstance(item, ast.FunctionDef) and item.name == method:
                    return (
                        [f"{cls}.{method} awaits"]
                        if any(isinstance(n, ast.Await) for n in ast.walk(item))
                        else []
                    )
    return [f"{cls}.{method} not found"]


def g_r3(files: dict[str, str]) -> list[str]:
    return awaits_in(files["session/task_scope.py"], "TaskScope", "cancel") + awaits_in(
        files["cli/app_tasks.py"], "AppTasks", "accept"
    )


def g_r5(files: dict[str, str]) -> list[str]:
    bad: list[str] = []
    for node in ast.walk(ast.parse(files.get("cli/run_cmd.py", ""))):
        if isinstance(node, ast.Call) and any(k.arg == "scope" for k in node.keywords):
            bad.append("cli/run_cmd.py passes scope=")
    for name, src in files.items():
        if name == "cli/app_tasks.py":
            continue
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "TaskScope":
                bad.append(f"{name} constructs a TaskScope")
    return bad


def register_queue_receivers(src: str) -> list[str]:
    out: list[str] = []
    for node in ast.walk(ast.parse(src)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "register_queue"
        ):
            out.append(ast.unparse(node.func.value))
    return out


def g_r6(files: dict[str, str]) -> list[str]:
    bad: list[str] = []
    for name in ("cli/app_tasks.py", "cli/session_cmd.py"):
        receivers = register_queue_receivers(files.get(name, ""))
        switch = sum(1 for r in receivers if "switch" in r)
        scope = sum(1 for r in receivers if "scope" in r)
        if switch > scope:
            bad.append(f"{name}: a ConfirmQueue registered with the switch but not with the task's scope")
    return bad


def test_g_r2_one_task_cancel_builder() -> None:
    assert g_r2(sources()) == [], FIX


def test_g_r3_no_await_in_the_cancel() -> None:
    assert g_r3(sources()) == [], FIX


def test_g_r5_hc_run_never_has_a_scope() -> None:
    assert g_r5(sources()) == [], FIX


def test_g_r6_confirm_queues_follow_the_scope() -> None:
    assert g_r6(sources()) == [], FIX


def test_planted_violations_are_caught() -> None:
    files = sources()
    planted = dict(files)
    planted["session/other.py"] = "x = TaskCancel(v=1)\n"
    planted["cli/run_cmd.py"] = (
        files["cli/run_cmd.py"] + "\nfrom hc.session import task_handoff\nrun_one(scope=s)\n"
    )
    assert len(g_r2(planted)) == 2 and g_r5(planted)
    planted = dict(files)
    planted["session/task_scope.py"] = "class TaskScope:\n    async def cancel(self):\n        await x\n"
    assert g_r3(planted)
    planted["cli/anything.py"] = "s = TaskScope(a)\n"
    assert g_r5(planted)
    planted = dict(files)
    planted["cli/session_cmd.py"] = files["cli/session_cmd.py"] + "\nswitch.register_queue(q, e)\n"
    assert g_r6(planted)
