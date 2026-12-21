"""F194 guardrail (contract D7, ADR 0062): one rule for every action path.

- The only caller of `rebind_keys_focus(` under brain/hc is hc/session/session_steps.py (every path enters
  through `Session.submit` / `submit_confirmed` -> `_before_step` -> `session_steps.before_step`).
- The only module that picks a focused element out of an observation's `.elements` for the gate is
  hc/session/fresh_focus.py (which reads table rows); step_check.py keeps its own F050/F179 focus rules.
- No module under hc/safety reads `keys_focus` except ticket_body.py.
- Undo (F063) and the planner share `Session.submit`: undo_step never calls the dispatcher or the resolver's
  re-bind itself.
Each scan is a pure function over source text, with a planted test.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BRAIN = ROOT / "brain/hc"
FIX = "Fix: keys are judged on a fresh focus only through session_steps.before_step (F194, ADR 0062)"
FOCUS_PICKERS = frozenset({"session/fresh_focus.py", "session/step_check.py"})


def _calls(tree: ast.AST, name: str) -> list[int]:
    return [
        n.lineno
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == name
    ]


def _reads(tree: ast.AST, name: str) -> list[int]:
    found = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == name]
    found += [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Constant) and n.value == name]
    return found


def focus_picks(source: str) -> list[int]:
    """`"focused" in <x>.flags` inside a comprehension over `<y>.elements` (a body's wire elements)."""
    tree = ast.parse(source)
    found: list[int] = []
    for comp in (n for n in ast.walk(tree) if isinstance(n, ast.ListComp | ast.GeneratorExp | ast.SetComp)):
        over_elements = any(
            isinstance(g.iter, ast.Attribute) and g.iter.attr == "elements" for g in comp.generators
        )
        tests = [c for g in comp.generators for c in g.ifs]
        focused = any(
            isinstance(n, ast.Compare) and isinstance(n.left, ast.Constant) and n.left.value == "focused"
            for t in tests
            for n in ast.walk(t)
        )
        if over_elements and focused:
            found.append(comp.lineno)
    return found


def _modules() -> list[tuple[str, ast.Module, str]]:
    out = []
    for path in sorted(BRAIN.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        out.append((path.relative_to(BRAIN).as_posix(), ast.parse(source), source))
    return out


def test_only_session_steps_rebinds_keys_focus() -> None:
    callers = {rel for rel, tree, _ in _modules() if _calls(tree, "rebind_keys_focus")}
    assert callers == {"session/session_steps.py"}, f"{callers}. {FIX}"


def test_only_fresh_focus_picks_a_focus_out_of_an_observation() -> None:
    offenders = {rel for rel, _, source in _modules() if focus_picks(source)} - FOCUS_PICKERS
    assert not offenders, f"{offenders}. {FIX}"


def test_planted_focus_pick_is_found() -> None:
    planted = 'rows = [e for e in body.elements if "focused" in e.flags]\n'
    assert focus_picks(planted) == [1]
    assert focus_picks('rows = [r for r in table.rows if "focused" in r.flags]\n') == []


def test_only_ticket_body_reads_keys_focus_in_safety() -> None:
    readers = {rel for rel, tree, _ in _modules() if rel.startswith("safety/") and _reads(tree, "keys_focus")}
    assert readers == {"safety/ticket_body.py"}, f"{readers}. {FIX}"


def test_undo_and_planner_share_before_step() -> None:
    session = ast.parse((BRAIN / "session/session.py").read_text(encoding="utf-8"))
    for method in (
        n
        for n in ast.walk(session)
        if isinstance(n, ast.AsyncFunctionDef) and n.name in ("submit", "submit_confirmed")
    ):
        assert _calls(method, "_before_step"), f"{method.name} must run _before_step. {FIX}"
    undo = ast.parse((BRAIN / "session/undo_step.py").read_text(encoding="utf-8"))
    assert _calls(undo, "submit") and not _calls(undo, "dispatch") and not _calls(undo, "rebind_keys_focus")
    steps = ast.parse((BRAIN / "session/session_steps.py").read_text(encoding="utf-8"))
    before = next(
        n for n in ast.walk(steps) if isinstance(n, ast.AsyncFunctionDef) and n.name == "before_step"
    )
    assert any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_rebind_keys"
        for n in ast.walk(before)
    ), FIX
