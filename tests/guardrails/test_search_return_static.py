"""F186 guardrail (contract § 5, I2): one rule decides a search Return. Outside hc.safety.search_return, no
module of the brain reads `subrole` or `in_web` for a decision; only the plumbing carries them. Both the
classifier and the label stage call `search_kind`. The rule module does no I/O and no logging."""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2]
BRAIN = ROOT / "brain/hc"
RULE = "safety/search_return.py"
# F187 (spec S-4a, L24): the line-break rule decides on in_web (a web text area) and on the pinned
# developer-tools facts (role, subrole, label); it never qualifies a search Return.
LINE_BREAK_RULE = "safety/confirm_rules.py"
# F195 (L37): a window's close button is an AXButton with subrole AXCloseButton and in_web exactly False; the
# close rule reads both to make a close just run and never qualifies a search Return.
CLOSE_RULE = "safety/close.py"
# ADR 0067 (security pass 2026-12-22 LOW): a tap into a long note just runs only in a native text area or
# field (in_web exactly False); it never qualifies a search Return.
LONG_TEXT_RULE = "safety/long_text.py"
# chrome-task: the prompt budget orders rows (the app's own controls before web page content) on in_web, once;
# it decides only which rows the planner sees first, never a Return, a gate outcome or a confirmation.
PROMPT_ORDER = "prompts/budget.py"
# Human 2026-12-23 + security pass HIGH: a Return on a focused link is a click only on a web link (in_web)
# in a plain window with no default button; it never qualifies a search Return.
RETURN_PRESS = "safety/return_press.py"
# Engine Lists (docs/engine/plan.md § 10.3): a map group's landmark subrole (navigation, header, footer)
# lowers a repeated-items list's score, and a dialog subrole marks a consent banner as modal (which
# button the reflex presses through the gate); neither decides a Return, a gate outcome or a confirmation.
LISTS = ("engine/lists.py", "engine/consent.py")
# Modules that only carry the facts (wire -> table -> resolver -> TargetInfo); none decides on them.
PLUMBING = {
    "wire/observe.py",
    "observe/table.py",
    "session/resolver.py",
    "safety/intent.py",
    "wire/cu.py",
    "cu/view.py",
    "cu/map_view.py",  # v1.31 (seam review M(c)): map element subrole -> TargetInfo, carried only
}  # vision-core: hit facts -> TargetInfo (carried, never decided on)
FACTS = {"subrole", "in_web", "window_default_button", "in_search", "in_toolbar", "autocomplete"}  # ADR 0072
FIX = "Fix: decide on subrole/in_web only in hc/safety/search_return.py (F186, contract § 5)."


def _reads(path: Path) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr in FACTS]


def test_only_the_rule_module_reads_the_facts() -> None:
    offenders = []
    for path in sorted(BRAIN.rglob("*.py")):
        rel = path.relative_to(BRAIN).as_posix()
        if (
            rel in (RULE, LINE_BREAK_RULE, CLOSE_RULE, LONG_TEXT_RULE, PROMPT_ORDER, RETURN_PRESS, *LISTS)
            or rel in PLUMBING
        ):
            continue
        offenders += [f"{rel}:{line}" for line in _reads(path)]
    assert not offenders, f"{offenders} read subrole/in_web. {FIX}"


def test_the_prompt_budget_reads_in_web_once() -> None:
    assert len(_reads(BRAIN / PROMPT_ORDER)) == 1, f"{PROMPT_ORDER}: in_web once, for row order. {FIX}"


def test_intent_reads_them_only_to_validate_and_flag() -> None:
    # intent.py: TargetInfo's _valid type checks (in_web and window_default_button twice each, subrole once)
    # and the in-page flag of the search path (R2-2), nothing else. ADR 0072: _valid checks the 3 new facts.
    lines = _reads(BRAIN / "safety/intent.py")
    assert len(lines) <= 7, f"intent.py reads subrole/in_web at {lines}. {FIX}"


def test_classifier_and_label_stage_both_call_search_kind() -> None:
    for rel in ("safety/intent.py", "safety/label_stage.py"):
        tree = ast.parse((BRAIN / rel).read_text(encoding="utf-8"))
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                 and n.func.id == "search_kind"]  # fmt: skip
        assert calls, f"{rel} must call search_kind. {FIX}"


def test_rule_module_is_pure() -> None:
    tree = ast.parse((BRAIN / RULE).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    allowed = {"re", "unicodedata", "typing", "__future__"}
    bad = {m for m in imported if m not in allowed and not m.startswith(("hc.core", "hc.safety"))}
    assert not bad, f"search_return imports {bad}: no I/O, logging or other layers. {FIX}"
