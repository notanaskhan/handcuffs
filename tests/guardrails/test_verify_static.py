"""F061 guardrails (docs/sprints/F061.md § 3 T22, Rev 2 § 11.5 T30, § 11.12 T37).

- T22: the outcome modules never send, submit or build an act, never write a file, and no module under
  hc/session reads an attribute named `readback` (screen text read back by the client stays out of the brain).
- T30: `failure_note` is referenced only by outcome.py and (since F067) replan.py.
- T37: run_once.py stays at 400 lines or fewer.
Each scan is a pure function over source text, with a planted test.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SESSION = ROOT / "brain/hc/session"
OUTCOME_MODULES = ("outcome.py", "outcome_log.py", "verify_step.py")
BANNED_CALLS = frozenset({"submit", "submit_confirmed", "deliver", "send", "open", "write_text",
                          "write_bytes", "dispatch", "dispatch_confirmed"})  # fmt: skip
BANNED_IMPORTS = frozenset({"Act", "Dispatcher", "ActSender", "ActOutbox"})
FIX = "Fix: outcome code records and reports; it never acts, sends or writes (F061 safety invariants 2 and 8)"


def call_violations(source: str, name: str) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if called in BANNED_CALLS:
                found.append(f"{name}:{node.lineno} {called}()")
        if isinstance(node, ast.ImportFrom):
            found += [f"{name}:{node.lineno} import {a.name}" for a in node.names if a.name in BANNED_IMPORTS]
    return found


def readback_reads(source: str, name: str) -> list[str]:
    return [f"{name}:{n.lineno}" for n in ast.walk(ast.parse(source))
            if isinstance(n, ast.Attribute) and n.attr == "readback"]  # fmt: skip


def note_users(source: str, name: str) -> list[str]:
    return [f"{name}:{n.lineno}" for n in ast.walk(ast.parse(source))
            if (isinstance(n, ast.Name) and n.id == "failure_note")
            or (isinstance(n, ast.Attribute) and n.attr == "failure_note")
            or (isinstance(n, ast.alias) and n.name == "failure_note")]  # fmt: skip


def test_outcome_modules_never_act_send_or_write() -> None:
    found = []
    for name in OUTCOME_MODULES:
        found += call_violations((SESSION / name).read_text(encoding="utf-8"), name)
    assert found == [], f"{found}. {FIX}"


def test_the_call_scan_catches_a_plant() -> None:
    plant = "from hc.wire.codec import Act\nasync def f(s):\n    await s.submit(1)\n    open('x', 'w')\n"
    assert len(call_violations(plant, "plant.py")) == 3


def test_no_session_module_reads_readback() -> None:
    found = []
    for path in sorted(SESSION.glob("*.py")):
        found += readback_reads(path.read_text(encoding="utf-8"), path.name)
    assert found == [], f"{found}. Fix: the client's readback is screen text; never read it in the brain"
    assert readback_reads("x = answer.body.readback\n", "plant.py") == ["plant.py:1"]


def test_failure_note_is_used_only_by_replan() -> None:  # F067 § 2.5: the one fixed note's one caller
    found = []
    for path in sorted((ROOT / "brain/hc").rglob("*.py")):
        if path.name not in ("outcome.py", "replan.py") or path.parent != SESSION:
            found += note_users(path.read_text(encoding="utf-8"), str(path.relative_to(ROOT)))
    assert found == [], f"{found}. Fix: only hc.session.replan.retry_note builds the failure note (F067)"
    assert note_users("from hc.session.outcome import failure_note\n", "plant.py") == ["plant.py:1"]


def test_run_once_stays_small() -> None:
    lines = (SESSION / "run_once.py").read_text(encoding="utf-8").count("\n")
    assert lines <= 400, f"run_once.py has {lines} lines. Fix: move the F061 wrappers into verify_step.py"
