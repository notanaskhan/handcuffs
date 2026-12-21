"""F063 test step 4 (docs/sprints/F063.md T18; spec US-10, non-goal "Promising ⌘Z for agent edits"): no
user-facing string tells the user to press ⌘Z / Cmd-Z. Undo is the agent's own (its journal), never the app's.

Scanned: every string constant in brain/hc (docstrings excluded: they are developer notes, not output) and
every Swift string literal in app/Sources (comments excluded). Each scan has a planted positive control.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CMD_Z = re.compile(r"(?i)(⌘|\bcmd|\bcommand|\bctrl|\bcontrol)\s*[-+]?\s*z\b")
FIX = "Fix: undo is the agent's own (docs/sprints/F063.md, spec US-10); never tell the user to press ⌘Z"
SWIFT_STRING = re.compile(r'"(?:[^"\\\n]|\\.)*"')


def _docstrings(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                ids.add(id(first.value))
    return ids


def python_hits(source: str) -> list[str]:
    tree = ast.parse(source)
    skip = _docstrings(tree)
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip
            and CMD_Z.search(n.value)]  # fmt: skip


def swift_hits(source: str) -> list[str]:
    code = "\n".join(line.split("//", 1)[0] for line in source.splitlines())
    return [s for s in SWIFT_STRING.findall(code) if CMD_Z.search(s)]


def test_no_python_string_mentions_cmd_z() -> None:
    bad = [f"{p.relative_to(ROOT)}: {hit!r}" for p in sorted((ROOT / "brain/hc").rglob("*.py"))
           for hit in python_hits(p.read_text(encoding="utf-8"))]  # fmt: skip
    assert bad == [], FIX


def test_no_swift_string_mentions_cmd_z() -> None:
    bad = [f"{p.relative_to(ROOT)}: {hit}" for p in sorted((ROOT / "app/Sources").rglob("*.swift"))
           for hit in swift_hits(p.read_text(encoding="utf-8"))]  # fmt: skip
    assert bad == [], FIX


def test_no_rules_or_prompt_data_mentions_cmd_z() -> None:
    for base in ("brain/hc/safety/rules", "brain/hc/prompts"):
        for p in sorted((ROOT / base).rglob("*")):
            if p.is_file() and p.suffix in (".toml", ".txt", ".md", ".json"):
                assert not CMD_Z.search(p.read_text(encoding="utf-8")), f"{p}: {FIX}"


def test_planted_strings_are_caught() -> None:
    for text in ("press ⌘Z to undo", "Cmd-Z", "cmd+z", "Command Z", "ctrl+z", "Control-Z"):
        assert python_hits(f"X = {text!r}\n") == [text]
        assert swift_hits(f'let x = "{text}"') == [f'"{text}"']
    assert python_hits('"""press ⌘Z"""\n') == []  # a module docstring is not output
    assert swift_hits('// press ⌘Z\nlet x = "ok"') == []
    assert python_hits("X = 'cmd zebra, control zone'\n") == []
